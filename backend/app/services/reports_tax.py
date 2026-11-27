"""Reports: tax (providers added after the first report engine in reports.py; each registers with @report and replaces an earlier provider of the same id).

All six tax reports read one picture of an employee's fiscal year (July to June), built by `fiscal_years`:
- the months that have an approved payslip are *actual* (gross, basic, additions, deductions and the income tax collected come from the payslip);
- the months after the last payslip, up to June, are *projected* at the employee's current salary, only for active employees and only for a fiscal year that has not ended;
- the annual tax liability is the payroll setup's slab tax (``payroll-setup:<name>`` setting ``taxSlabs``, ``payroll.slab_tax``) on the taxable income of the year, less approved tax adjustments;
  when the setup has no slab table the liability is the tax collected so far plus the latest payslip's tax for every projected month (the report says so in its note);
- remaining tax = liability - opening tax - tax paid (opening tax is not stored, so it is 0).
Pending and rejected payslips are not counted: tax is collected when a payslip is approved.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.models import Employee, EmployeeSalary, Payslip
from app.services import leave as leave_service
from app.services import payroll as engine
from app.services.reports import MONTHS, Ctx, Result, fmt, num, profile, report, request_rows

# Report ids in this module that need the payroll permission (salary data).
PAYROLL_IDS: set[str] = {"taxcertificate", "taxreconciliationreport", "taxliabilityreport", "YearlyTaxComputation", "yearlytaxreport", "MonthlyTaxReport"}

ZERO = Decimal(0)
NO_RECORD = "-- No Record Found --"
COMPANY = "The Apex Solutions"
SHORT_MONTHS = ["July", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "March", "April", "May", "June"]
NO_SLAB_NOTE = "The payroll setup has no tax slabs, so the tax liability is the tax collected on the payslips so far plus the latest payslip's tax for each remaining month."
Month = tuple[int, int]


# ---- fiscal year ----------------------------------------------------------------------------------------------------


def fiscal_start(ctx: Ctx) -> int:
    """The first calendar year of the fiscal year chosen on the form ("2026" or "2026-2027" is 2026-2027); the one containing today when none is chosen."""
    chosen = re.match(r"\d{4}", ctx.get("fiscal_year"))
    if chosen:
        return int(chosen.group())
    return ctx.today.year if ctx.today.month >= 7 else ctx.today.year - 1


def fiscal_months(start: int) -> list[Month]:
    return [(start, m) for m in range(7, 13)] + [(start + 1, m) for m in range(1, 7)]


def fiscal_label(start: int) -> str:
    return f"{start}-{start + 1}"


def plain(value: Decimal) -> str:
    """2 decimals, no thousands separator (2070000.00)."""
    return f"{engine.r2(value):.2f}"


def parse(value: Any) -> date | None:
    return leave_service.parse_day(str(value or ""))


# ---- classification of payslip lines ------------------------------------------------------------------------------------

ADDITION_KEYS = ["allowances", "recurring", "arrears", "overtime", "encashment", "commission", "pf", "vps", "bonus", "expense"]
UNEARNED_KEYS = ["absence", "missing", "penalty", "sandwich", "pre_decrement", "deduction"]


def classify_addition(label: str) -> str:
    low = label.lower()
    if low.startswith("allowance"):
        return "allowances"
    if "arrear" in low:
        return "arrears"
    if "overtime" in low:
        return "overtime"
    if "leave encash" in low:
        return "encashment"
    if "commission" in low:
        return "commission"
    if "bonus" in low:
        return "bonus"
    if "reimbursement" in low or "expense" in low:
        return "expense"
    return "recurring"


def classify_deduction(label: str) -> str:
    low = label.lower()
    if "post leaving" in low:
        return "post_leaving"
    if "extra tax" in low:
        return "extra_tax"
    if "pre joining" in low or "lwp" in low or "lwop" in low or "absent" in low or "absence" in low:
        return "absence"
    if "missing" in low:
        return "missing"
    if "penalty" in low:
        return "penalty"
    if "sandwich" in low or "club" in low:
        return "sandwich"
    if "arrear" in low:
        return "pre_decrement"
    if low.startswith("deduction"):
        return "deduction"
    return "other"


@dataclass
class Slot:
    """One month's approved payslip figures (a Salary and an FnF payslip of the same month are added together)."""

    year: int
    month: int
    basic: Decimal = ZERO
    gross: Decimal = ZERO
    transport: Decimal = ZERO
    tax: Decimal = ZERO
    adds: dict[str, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    cuts: dict[str, Decimal] = field(default_factory=lambda: defaultdict(Decimal))

    def add(self, slip: Payslip, cfg: dict[str, Any]) -> None:
        lines = slip.lines or {}
        earnings = [(str(label), engine.money(amount)) for label, amount in lines.get("earnings") or []]
        basic = sum((amount for label, amount in earnings if label.lower().startswith("basic")), ZERO)
        self.basic += basic or slip.gross
        self.gross += slip.gross
        self.tax += slip.tax
        self.transport += sum((amount for label, amount in earnings if "transport" in label.lower()), ZERO)
        for label, amount in ((str(label), engine.money(amount)) for label, amount in lines.get("additions") or []):
            self.adds[classify_addition(label)] += amount
            if "transport" in label.lower():
                self.transport += amount
        for label, amount in ((str(label), engine.money(amount)) for label, amount in lines.get("deductions") or []):
            self.cuts[classify_deduction(label)] += amount
        for label, amount in ((str(label), engine.money(amount)) for label, amount in lines.get("employer") or []):
            low = label.lower()
            if "provident" in low and cfg.get("pfTax") == "Yes":
                self.adds["pf"] += amount
            elif "pension" in low and cfg.get("vpsTax") == "Yes":
                self.adds["vps"] += amount

    @property
    def unearned(self) -> Decimal:
        return sum((self.cuts[key] for key in UNEARNED_KEYS), ZERO)

    @property
    def income_additions(self) -> Decimal:
        return sum((self.adds[key] for key in ADDITION_KEYS), ZERO)


@dataclass
class Year:
    """An employee's fiscal year: paid months, projected months and the tax figures derived from them."""

    employee: Employee
    start: int
    setup: str
    cfg: dict[str, Any]
    slabs: list[dict[str, Any]]
    slots: dict[Month, Slot]
    projected: list[Month] = field(default_factory=list)
    p_gross: Decimal = ZERO
    p_basic: Decimal = ZERO
    p_transport: Decimal = ZERO
    p_tax: Decimal = ZERO
    credits: list[tuple[str, Decimal]] = field(default_factory=list)
    opening: Decimal = ZERO

    def _sum(self, getter) -> Decimal:
        return sum((getter(slot) for slot in self.slots.values()), ZERO)

    def adds(self, key: str) -> Decimal:
        return self._sum(lambda s: s.adds[key])

    def cuts(self, key: str) -> Decimal:
        return self._sum(lambda s: s.cuts[key])

    @property
    def months_projected(self) -> int:
        return len(self.projected)

    @property
    def basic_actual(self) -> Decimal:
        return self._sum(lambda s: s.basic)

    @property
    def basic_projected(self) -> Decimal:
        return self.p_basic * self.months_projected

    @property
    def basic(self) -> Decimal:
        return self.basic_actual + self.basic_projected

    @property
    def gross_actual(self) -> Decimal:
        return self._sum(lambda s: s.gross)

    @property
    def gross_projected(self) -> Decimal:
        return self.p_gross * self.months_projected

    @property
    def gross_salary(self) -> Decimal:
        """The annual gross salary: payslip gross of the paid months plus the projected months."""
        return self.gross_actual + self.gross_projected

    @property
    def additions(self) -> Decimal:
        return self._sum(lambda s: s.income_additions)

    @property
    def total_gross(self) -> Decimal:
        return self.gross_salary + self.additions

    @property
    def post_leaving(self) -> Decimal:
        return self.cuts("post_leaving")

    @property
    def unearned(self) -> Decimal:
        """Deductions that lower the income: absence, pre-joining days, missing, penalty (when the setup counts it), sandwich, pre decrement arrears, deductions."""
        skip = ZERO if self.cfg.get("penaltyInTax", "Yes") == "Yes" else self.cuts("penalty")
        return self._sum(lambda s: s.unearned) - skip

    @property
    def taxable_income(self) -> Decimal:
        return max(ZERO, self.total_gross - self.post_leaving - self.unearned)

    @property
    def paid(self) -> Decimal:
        return self._sum(lambda s: s.tax)

    @property
    def extra_tax(self) -> Decimal:
        return self.cuts("extra_tax")

    @property
    def credit(self) -> Decimal:
        return sum((amount for _, amount in self.credits), ZERO)

    @property
    def gross_tax(self) -> Decimal:
        if self.slabs:
            return engine.slab_tax(self.taxable_income, self.slabs)
        return self.paid + self.p_tax * self.months_projected

    @property
    def liability(self) -> Decimal:
        return max(ZERO, self.gross_tax - self.credit)

    @property
    def remaining(self) -> Decimal:
        return self.liability - self.opening - self.paid

    @property
    def projected_tax(self) -> Decimal:
        """The tax still to be collected over the projected months (never negative)."""
        return max(ZERO, self.remaining) if self.projected else ZERO

    @property
    def slab_row(self) -> dict[str, Any] | None:
        income = self.taxable_income
        for slab in self.slabs:
            low, high = engine.money(slab.get("from")), engine.money(slab.get("to"))
            if low <= income and (high == 0 or income <= high):
                return slab
        return None

    @property
    def period_text(self) -> str:
        return fiscal_label(self.start)


def _credit_rows(ctx: Ctx, months: list[Month]) -> dict[int, list[tuple[str, Decimal]]]:
    """Approved Tax Adjustment requests (a tax credit for a month) of the fiscal year, per employee."""
    wanted = set(months)
    out: dict[int, list[tuple[str, Decimal]]] = defaultdict(list)
    for row, _data, values, employee in request_rows(ctx, "tax-adjustment"):
        if employee is None or row.status not in engine.APPROVED:
            continue
        if any(engine._month_of(values, year, month) for year, month in wanted):
            out[employee.id].append((str(values.get("Title") or values.get("Remarks") or "Tax Adjustment"), engine.money(values.get("Amount"))))
    return out


def fiscal_years(ctx: Ctx) -> tuple[int, list[Year]]:
    """(fiscal start year, one `Year` per employee who has an approved payslip in it or, for a fiscal year not yet over, an active salary setup)."""
    start = fiscal_start(ctx)
    months = fiscal_months(start)
    month_set = set(months)
    setup_filter = ctx.chosen("payroll_setup")
    ids = [e.id for e in ctx.employees]
    slips: dict[int, list[Payslip]] = defaultdict(list)
    for slip in ctx.db.scalars(select(Payslip).where(Payslip.employee_id.in_(ids or [0]), Payslip.year.in_([start, start + 1])).order_by(Payslip.year, Payslip.month, Payslip.id)):
        if (slip.year, slip.month) in month_set and slip.status not in ("Rejected", "Pending") and (not setup_filter or slip.payroll_setup in setup_filter):
            slips[slip.employee_id].append(slip)
    salaries = {s.employee_id: s for s in ctx.db.scalars(select(EmployeeSalary).where(EmployeeSalary.employee_id.in_(ids or [0])))}
    credits = _credit_rows(ctx, months)
    configs: dict[str, dict[str, Any]] = {}
    still_open = date(start + 1, 6, 30) >= ctx.today
    out: list[Year] = []
    for e in ctx.employees:
        salary = salaries.get(e.id)
        own = slips.get(e.id, [])
        setup = (own[-1].payroll_setup if own else "") or (salary.payroll_setup if salary else "")
        if setup_filter and not own and (not salary or salary.payroll_setup not in setup_filter):
            continue
        active = e.account_status == "Active"
        if not own and not (still_open and active and salary):
            continue
        if setup not in configs:
            configs[setup] = engine.settings(ctx.db, setup) if setup else {}
        cfg = configs[setup]
        slots: dict[Month, Slot] = {}
        for slip in own:
            slots.setdefault((slip.year, slip.month), Slot(slip.year, slip.month)).add(slip, cfg)
        year = Year(e, start, setup, cfg, [s for s in (cfg.get("taxSlabs") or []) if isinstance(s, dict)], slots, credits=credits.get(e.id, []))
        _project(year, ctx, months, salary, active, still_open)
        out.append(year)
    return start, out


def _project(year: Year, ctx: Ctx, months: list[Month], salary: EmployeeSalary | None, active: bool, still_open: bool) -> None:
    """Fill the projected months: those after the last paid month (or from this month when nothing is paid yet) up to June, at the current salary."""
    if not active or not still_open:
        return
    paid = sorted(year.slots)
    last = year.slots[paid[-1]] if paid else None
    current = engine.money(salary.monthly_gross) if salary else (last.gross if last else ZERO)
    if not current:
        return
    if paid:
        first_open = paid[-1]
    else:
        # Nothing paid yet: start this month when it is in the fiscal year, else at the first month.
        this = (ctx.today.year, ctx.today.month)
        first = this if this in set(months) else months[0]
        first_open = (first[0] - 1, 12) if first[1] == 1 else (first[0], first[1] - 1)
    joined = parse(year.employee.joining_date)
    year.projected = [m for m in months if m > first_open and (not joined or m >= (joined.year, joined.month))]
    year.p_gross = engine.r2(current)
    if last and last.gross:
        year.p_basic = engine.r2(last.basic * current / last.gross)
        year.p_transport = last.transport
        year.p_tax = last.tax
    else:
        year.p_basic = engine.r2(current * engine.money(year.cfg.get("basicPercent") or 100) / 100)


# ---- shared pieces ------------------------------------------------------------------------------------------------------


def extra_tax_on(ctx: Ctx) -> bool:
    return ctx.on("show_extra_tax")


def leaving(e: Employee) -> str:
    return fmt(parse(profile(e, "LeavingDate"))) if e.account_status != "Active" and parse(profile(e, "LeavingDate")) else "--"


def joining(e: Employee) -> str:
    return fmt(parse(e.joining_date)) if parse(e.joining_date) else "--"


def department(e: Employee) -> str:
    return e.department.name if e.department else "--"


def sort_years(ctx: Ctx, years: list[Year]) -> list[Year]:
    if ctx.on("sort_by_employee_code"):
        return sorted(years, key=lambda y: y.employee.code)
    return years


def slab_text(year: Year) -> str:
    slab = year.slab_row
    if not slab:
        return "--"
    high = engine.money(slab.get("to"))
    return f"{num(slab.get('from'))} - {num(high) if high else 'and above'} @ {engine.money(slab.get('tax'))}%"


def unit_words(n: int) -> str:
    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
    parts = []
    if n >= 100:
        parts.append(f"{ones[n // 100]} Hundred")
        n %= 100
    if n >= 20:
        parts.append(tens[n // 10] + (f"-{ones[n % 10]}" if n % 10 else ""))
    elif n:
        parts.append(ones[n])
    return " ".join(parts)


def words(n: int) -> str:
    """A whole number in words, grouped the Pakistani way (Thousand, Lakh, Crore, Arab)."""
    if n == 0:
        return "Zero"
    parts = []
    for size, name in ((10**9, "Arab"), (10**7, "Crore"), (10**5, "Lakh"), (1000, "Thousand")):
        if n >= size:
            parts.append(f"{unit_words(n // size)} {name}")
            n %= size
    if n:
        parts.append(unit_words(n))
    return " ".join(parts)


def rupees(amount: Decimal) -> str:
    """'Rs.150 (One Hundred Fifty)'; paisa are added when there are any."""
    amount = engine.r2(amount)
    whole = int(amount)
    paisa = int((amount - whole) * 100)
    if paisa:
        return f"Rs.{whole:,}.{paisa:02d} ({words(whole)} and {words(paisa)} Paisa)"
    return f"Rs.{whole:,} ({words(whole)})"


def employee_detail(year: Year, wide: bool = False) -> tuple[list[str], list[str]]:
    e = year.employee
    if wide:  # Tax Reconciliation
        return ["Employee Code", "Employee Name", "Department", "Designation", "Cnic No", "Payroll Setup", "Tax Slab", "Joining Date", "Leaving Date"], [e.code, e.name, department(e), e.designation or "--", e.cnic or "--", year.setup or "--", slab_text(year), joining(e), leaving(e)]
    return ["Employee Code", "Employee Name", "Department Name", "Designation Name", "CNIC", "Payroll Setup", "Joining Date", "Leaving Date"], [e.code, e.name, department(e), e.designation or "--", e.cnic or "--", year.setup or "--", joining(e), leaving(e)]


def finish(ctx: Ctx, title: str, years: list[Year], docs: list[dict[str, Any]], start: int, note: str = "", slabs: bool = True) -> Result:
    notes = [note] if note else []
    if slabs and any(not y.slabs for y in years):
        notes.append(NO_SLAB_NOTE)
    if not years:
        notes.append(f"No employee has an approved payslip in the fiscal year {fiscal_label(start)}.")
    return Result(title, [], [], subtitle=f"For The Fiscal Year : {fiscal_label(start)}", note=" ".join(notes), documents=docs)


# ---- Tax Certificate ----------------------------------------------------------------------------------------------------


@report("taxcertificate")
def tax_certificate(ctx: Ctx) -> Result:
    """One certificate per employee for the fiscal year: the income tax collected on the approved payslips, with the company as the issuer."""
    start, years = fiscal_years(ctx)
    years = [y for y in sort_years(ctx, years) if y.slots]
    issued = ctx.today.strftime("%d-%b-%y")
    period = f"01-Jul-{str(start)[2:]} To 30-Jun-{str(start + 1)[2:]}"
    extras = [label for label in ("Date of Deposit", "SBP/NBP Treasury", "Branch/City", "Challan /Treasury No/CPR No.") if label in ctx.extras]
    docs = []
    for number, year in enumerate(years, start=1):
        e = year.employee
        collected, earned = year.paid, year.gross_actual + year.additions
        sections: list[dict[str, Any]] = [
            {"type": "title", "text": e.name},
            {"type": "text", "text": str(profile(e, "Address") or "--")},
            {"type": "text", "text": ", ".join(part for part in (e.city, e.country) if part) or "--"},
            {"type": "kv", "style": "certificate", "title": "Certificate of Collection or Deduction of Income Tax (Including Salary) Under Rule 42", "columns": 1, "pairs": [
                ["Serial No", f"{start}{number:04d}"], ["Date Issued", issued], ["Certified that a sum of Rs.", rupees(collected)],
                ["on account of income tax has been collected from", e.name], ["Holding NIC Number", e.cnic or "--"], ["Holding NTN Number", profile(e, "NTNNo") or "--"],
                ["During the Period", period], ["Under Section", "149"], ["On account of", "Salary"], ["On the Value/ Amount of Rupee", num(earned)],
            ]},
            {"type": "text", "text": "This is to further certify that the tax collected/deducted has been deposited in the Federal Government Account as per the following details:"},
        ]
        if ctx.on("show_monthly_tax_breakup") or extras:
            # FlowHCM's table: the month ("January 2021"), the gross salary and the tax collected, then the deposit details that were ticked.
            rows = [[f"{MONTHS[m - 1]} {y}", num(slot.gross), num(slot.tax), *["--"] * len(extras)] for (y, m), slot in sorted(year.slots.items())]
            rows.append(["Total", num(sum((slot.gross for slot in year.slots.values()), ZERO)), num(collected), *[""] * len(extras)])
            sections.append({"type": "table", "columns": ["Month", "Gross Salary Rs.", "Tax Collected Rs.", *extras], "rows": rows, "boldLast": True})
        sections.append({"type": "kv", "style": "certificate", "title": "Certificate issued by:", "columns": 1, "pairs": [
            ["Name", COMPANY], ["Address", "--"], ["NTN", "--"], ["Date", ""], ["Signature", ""], ["Name", ""], ["Designation", ""], ["Seal", ""],
        ]})
        docs.append({"title": "Tax Certificate", "subtitle": f"For The Fiscal Year : {fiscal_label(start)}", "sections": sections})
    note = "The deposit details (date of deposit, treasury, branch, challan / CPR number) are not stored, so they show --." if extras else ""
    return finish(ctx, "Tax Certificate", years, docs, start, note, slabs=False)


# ---- Tax Reconciliation Report ------------------------------------------------------------------------------------------


@report("taxreconciliationreport")
def tax_reconciliation(ctx: Ctx) -> Result:
    start, years = fiscal_years(ctx)
    years = sort_years(ctx, years)
    docs = []
    for year in years:
        head, values = employee_detail(year, wide=True)
        pf_vps = (year.adds("pf"), year.adds("vps"))
        rows = [
            ["Total Income", "", ""], ["Annual Gross Salary", "", num(year.gross_salary)], ["Allowances", "Add", num(year.adds("allowances"))],
            ["Is Recurring Allowances", "Add", num(year.adds("recurring"))], ["Pre Increment / Pre Month Arrears", "Add", num(year.adds("arrears"))],
            ["Overtime", "Add", num(year.adds("overtime"))], ["Leave Encashment", "Add", num(year.adds("encashment"))], ["Commission", "Add", num(year.adds("commission"))],
            ["PF", "Add", num(pf_vps[0])], ["VPS", "Add", num(pf_vps[1])],
            ["Exempt Income", "", ""], ["Exempt Salary", "Less", num(0)],
            ["Deductions", "", ""], ["Taxable Cash Amount", "Less", num(0)], ["Deduction", "Less", num(year.cuts("deduction"))],
            ["Pre Decrement Arrears", "Less", num(year.cuts("pre_decrement"))], ["Is Recurring Deduction", "Less", num(0)],
            ["Penalty", "Less", num(year.cuts("penalty") if year.cfg.get("penaltyInTax", "Yes") == "Yes" else 0)],
            ["Absence Deduction", "Less", num(year.cuts("absence") + year.post_leaving)], ["Missing Deduction", "Less", num(year.cuts("missing"))],
            ["Sandwich / Club Deduction", "Less", num(year.cuts("sandwich"))],
            ["Bonus", "", ""], ["Bonus", "Add", num(year.adds("bonus"))],
            ["Expense", "", ""], ["Expense", "Add", num(year.adds("expense"))],
            ["Tax Chargeable On Taxable Income", "", num(year.gross_tax)],
            ["Tax Adjustments", "", ""], ["Tax Credit", "Less", num(year.credit)],
            ["Tax Already Paid / Deducted To Date", "", ""], ["Opening Tax", "Less", num(year.opening)], ["Paid Tax", "Less", num(year.paid)],
        ]
        if extra_tax_on(ctx):
            rows += [["Extra Tax", "", ""], ["Extra Tax Deducted", "Less", num(year.extra_tax)]]
        paid = [[str(i), MONTHS[m - 1], str(y), num(slot.tax)] for i, ((y, m), slot) in enumerate(sorted(year.slots.items()), start=1)] or [["", NO_RECORD, "", ""]]
        docs.append({"title": "Tax Reconciliation Report", "subtitle": f"For The Fiscal Year : {fiscal_label(start)}", "sections": [
            {"type": "title", "text": "Employee Detail"}, {"type": "table", "columns": head, "rows": [values]},
            {"type": "title", "text": "Tax Summary"}, {"type": "table", "columns": ["Tax Summary", "Impact", "Amount"], "rows": rows},
            {"type": "title", "text": "Paid Tax"}, {"type": "table", "columns": ["S#", "Month", "Year", "Tax Deducted"], "rows": paid},
        ]})
    return finish(ctx, "Tax Reconciliation Report", years, docs, start, "Absence Deduction includes post leaving days. Opening tax, exempt income, deductible allowances and taxable cash amounts are not stored, so they show 0.00.")


# ---- Tax Liability Report -----------------------------------------------------------------------------------------------


@report("taxliabilityreport")
def tax_liability(ctx: Ctx) -> Result:
    start, years = fiscal_years(ctx)
    years = sort_years(ctx, years)
    docs = []
    for year in years:
        head, values = employee_detail(year)
        unearned_actual = year.unearned
        other_actual = year.gross_actual - year.basic_actual
        other_projected = year.gross_projected - year.basic_projected

        def line(title: str, actual: Decimal, projected: Decimal) -> list[str]:
            return [title, num(actual), num(projected), num(actual + projected), "0", num(0), num(actual + projected)]

        taxable_rows = [line("Absense Deduction", -unearned_actual, ZERO), line("Basic Salary", year.basic_actual, year.basic_projected)]
        if other_actual or other_projected:
            taxable_rows.append(line("Other Allowances (part of gross salary)", other_actual, other_projected))
        if year.additions:
            taxable_rows.append(line("Taxable Additions (arrears, overtime, bonus ...)", year.additions, ZERO))
        taxable_rows.append(line("Post Leaving Deduction", -year.post_leaving, ZERO))
        taxable_rows.append(["Total", "", "", "", "", num(0), num(year.taxable_income)])
        adjustments = [["Opening Tax", num(year.opening), num(0)]] + [[title, num(amount), num(amount)] for title, amount in year.credits]
        slab = year.slab_row
        if slab:
            calc = [[slab_text(year), num(year.taxable_income), num(slab.get("from")), num(slab.get("to")) if engine.money(slab.get("to")) else "--", num(slab.get("additional")),
                     f"{engine.money(slab.get('tax'))}%", num(0), num(year.gross_tax)]]
        else:
            calc = [["No tax slab in the payroll setup", num(year.taxable_income), "--", "--", "--", "--", "--", num(year.gross_tax)]]
        summary = [["Gross Tax", num(year.gross_tax)], ["Tax Credit/ Tax Adjustment", num(year.credit)], ["Tax Liability", num(year.liability)]]
        if extra_tax_on(ctx):
            summary.insert(2, ["Extra Tax", num(year.extra_tax)])
        docs.append({"title": "Tax Liability Report", "subtitle": f"For The Fiscal Year : {fiscal_label(start)}", "sections": [
            {"type": "title", "text": "Employee Detail"}, {"type": "table", "columns": head, "rows": [values]},
            {"type": "title", "text": "Taxable Salary"}, {"type": "table", "columns": ["Title", "Actual", "Projected", "Total", "Exempted %", "Exempt Amount", "Taxable"], "rows": taxable_rows, "boldLast": True},
            {"type": "title", "text": "Deductible Allowances"}, {"type": "table", "columns": ["Title", "Amount"], "rows": [[NO_RECORD, ""]]},
            {"type": "title", "text": "Tax Adjustments"}, {"type": "table", "columns": ["Claims/Tax Adjustments", "Claimed Amount", "Credit Amount"], "rows": adjustments},
            {"type": "title", "text": "Tax Calculation"},
            {"type": "table", "columns": ["Tax Slab", "Taxable Income", "Exceeding", "Not Exceeding", "Tax On Lower Amount", "Rate On Excess", "Fix Tax Amount", "Regular Amount"], "rows": calc},
            {"type": "lines", "rows": summary},
        ]})
    return finish(ctx, "Tax Liability Report", years, docs, start, "Absense Deduction covers every deduction that lowers the income (absence, pre-joining days, penalty and similar). Deductible allowances are not stored.")


# ---- Yearly Tax Computation ---------------------------------------------------------------------------------------------


@report("YearlyTaxComputation")
def yearly_computation(ctx: Ctx) -> Result:
    start, years = fiscal_years(ctx)
    years = sort_years(ctx, years)
    extra = extra_tax_on(ctx)
    tail = ["Post Leaving Deduction", "Taxable Income", "Opening Tax", "Tax Liability", "Paid Tax", *(["Extra Tax"] if extra else []), "Remaining Tax"]
    rows: list[list[str]] = []
    sums = [ZERO] * (2 + len(tail))
    for i, y in enumerate(years, start=1):
        figures = [y.basic, y.total_gross, y.post_leaving, y.taxable_income, y.opening, y.liability, y.paid, *([y.extra_tax] if extra else []), y.remaining]
        sums = [a + b for a, b in zip(sums, figures)]
        rows.append([str(i), y.employee.code, y.employee.name, *[plain(v) for v in figures]])
    if rows:
        rows.append(["", "", "Total", *[plain(v) for v in sums]])
    note = "Whole fiscal year: paid months from the payslips plus the remaining months at the current salary. Taxable Income = Total Gross Salary - Post Leaving Deduction - absence, pre-joining and similar deductions."
    return Result("Yearly Tax Computation", ["S#", "Employee Code", "Employee", "Basic Salary", "Total Gross Salary", *tail], rows, subtitle=f"For The Fiscal Year : {fiscal_label(start)}",
                  spans=[("", 3), ("Gross Salary", 2), ("", len(tail))], note=" ".join([note, NO_SLAB_NOTE] if any(not y.slabs for y in years) else [note]))


# ---- Yearly Tax Report --------------------------------------------------------------------------------------------------


@report("yearlytaxreport")
def yearly_report(ctx: Ctx) -> Result:
    """Income tax collected in each month of the fiscal year (0 when there is no approved payslip), with the year total."""
    start, years = fiscal_years(ctx)
    years = sort_years(ctx, years)
    months = fiscal_months(start)
    rows: list[list[str]] = []
    sums = [ZERO] * 13
    for i, y in enumerate(years, start=1):
        e = y.employee
        taxes = [y.slots[m].tax if m in y.slots else ZERO for m in months]
        figures = [*taxes, sum(taxes, ZERO)]
        sums = [a + b for a, b in zip(sums, figures)]
        rows.append([str(i), e.code, e.name, f"Station : {e.station or '--'} / Department : {department(e)} / Group : {e.employee_group or '--'} / Designation : {e.designation or '--'}", *[num(v) for v in figures]])
    if rows:
        rows.append(["", "", "Total", "", *[num(v) for v in sums]])
    return Result("Yearly Tax Report", ["S#", "Code", "Name", "Details", *SHORT_MONTHS, "Total"], rows, subtitle=f"Yearly Tax For The Fiscal Year {fiscal_label(start)}",
                  note="Tax collected on approved payslips only; months without an approved payslip show 0.00.")


# ---- Monthly Tax Report -------------------------------------------------------------------------------------------------


@report("MonthlyTaxReport")
def monthly_report(ctx: Ctx) -> Result:
    """Per employee: one row per month with an approved payslip, a Projected row for the remaining months, then the tax summary row."""
    start, years = fiscal_years(ctx)
    years = sort_years(ctx, years)
    rows: list[list[str]] = []
    for y in years:
        e = y.employee
        n = 0
        for (yr, mo), slot in sorted(y.slots.items()):
            n += 1
            rows.append([str(n), e.code, e.name, f"{MONTHS[mo - 1]} {yr}", num(slot.basic), num(slot.unearned + slot.cuts["post_leaving"]), num(slot.transport), num(slot.tax)])
        n += 1
        rows.append([str(n), e.code, e.name, "Projected", num(y.basic_projected), num(0), num(y.p_transport * y.months_projected), num(y.projected_tax)])
        withholding = ZERO
        rows.append(["", "", f"Taxable Income : {num(y.taxable_income)}", f"Tax Adjustment : {num(y.credit)}", f"Net Taxable Income : {num(y.taxable_income)}", f"Income Tax : {num(y.gross_tax)}",
                     f"WithHolding Tax : {num(withholding)}", f"Net Income Tax : {num(y.liability + withholding)}"])
    return Result("Monthly Tax Report", ["S#", "Employee Code", "Employee Name", "Month", "Basic Salary", "Absense Deduction", "Transportation Allowance", "Tax"], rows,
                  subtitle=f"For The Fiscal Year : {fiscal_label(start)}",
                  note="Projected covers the remaining months at the current salary. Tax Adjustment is the approved tax credits; Net Income Tax = Income Tax - tax adjustment (no separate withholding tax is stored). "
                       + (NO_SLAB_NOTE if any(not y.slabs for y in years) else ""))

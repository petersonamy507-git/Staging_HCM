"""Reports: payroll (providers added after the first report engine in reports.py; each registers with @report and replaces an earlier provider of the same id).

Everything here is read from what the application stores: payslips and their `lines`, Salary Setup (`employee_salaries`), the payroll setup settings,
approved overtime requests, the employee profile and the attendance days. A report whose source does not exist says so instead of inventing rows.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select

from app.models import Employee, EmployeeSalary, ListRecord, Payslip, SettingValue
from app.services import attendance as att
from app.services import employer_banks
from app.services.entity import processing_entity
from app.services import leave as leave_service
from app.services import payroll as engine
from app.services.reports import (
    MONTHS, Ctx, ReportError, Result, _attendance_figure, _label_amounts, _overtime, day_rows, dept, fmt, num, numbered, payslips, profile, report, sort_rows,
)

# Report ids in this module that need the payroll permission (salary data). The short/excess time report reads attendance only.
PAYROLL_IDS: set[str] = {"payslip", "payrollanalysis", "salarypayoutreport", "salaryreport", "salarysheet", "socialsecurityreport", "manualovertimeanalysis", "overtimepayoutreport", "dailywagesbyattendance", "dailywagessummary", "salaryAdvice"}

DEFAULT_COMPANY = "The Apex Solutions"
ZERO = Decimal(0)
OVERTIME_SCREEN = "overtime-request"
OVERTIME_TYPES = (("Weekday", "WeekdayHours"), ("Holiday", "HolidayHours"), ("Gazetted", "GazettedHours"), ("Special", "SpecialHours"))


# ---- shared helpers -------------------------------------------------------------------------------------------------


def _company(ctx: Ctx) -> str:
    """The company name from Company Settings; the name of the customer when nothing is saved there."""
    saved = ctx.db.scalar(select(SettingValue.value).where(SettingValue.screen == "org-company", SettingValue.field == "companyName"))
    return str(saved).strip() if saved and str(saved).strip() else DEFAULT_COMPANY


def _salaries(ctx: Ctx) -> dict[int, EmployeeSalary]:
    return {s.employee_id: s for s in ctx.db.scalars(select(EmployeeSalary))}


def _details(salary: EmployeeSalary | None) -> dict[str, Any]:
    return (salary.details if salary else None) or {}


def _day(value: str | None) -> str:
    found = leave_service.parse_day(value)
    return fmt(found) if found else "--"


def _month_text(year: int, month: int) -> str:
    return f"{MONTHS[month - 1]} {year}"


def _first_month(ctx: Ctx) -> tuple[int, int]:
    months = ctx.months()
    if not months:
        raise ReportError("Choose a month and a year.")
    return months[0]


class _Cycles:
    """The pay cycle (first and last day) of a month for a payroll setup, read once per setup."""

    def __init__(self, ctx: Ctx) -> None:
        self.db = ctx.db
        self.start_days: dict[str, int] = {}

    def of(self, setup: str, year: int, month: int) -> tuple[date, date]:
        if setup not in self.start_days:
            self.start_days[setup] = att.cycle_start_day(self.db, setup)
        return att.period_of(self.start_days[setup], year, month)


def _group_headers(ctx: Ctx, rows: list[tuple[Employee, list[str]]]) -> tuple[list[list[str]], dict[int, str]]:
    """Rows ordered by department or station when the Grouping toggle is on, with one heading line above each group."""
    if ctx.on("grouping_department_wise"):
        label, key = "Department", dept
    elif ctx.on("grouping_station_wise"):
        label, key = "Station", lambda e: e.station
    else:
        return [row for _e, row in rows], {}
    ordered = sorted(rows, key=lambda item: (key(item[0]) or "~", item[0].code))
    out: list[list[str]] = []
    headers: dict[int, str] = {}
    seen = None
    for e, row in ordered:
        if (key(e) or "--") != seen:
            seen = key(e) or "--"
            headers[len(out)] = f"{label} : {seen}"
        out.append(row)
    return out, headers


# ---- amount in words ------------------------------------------------------------------------------------------------

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
_SCALES = ["", "thousand", "million", "billion", "trillion"]


def _under_hundred(n: int) -> str:
    return _ONES[n] if n < 20 else _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")


def _under_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [f"{_ONES[hundreds]} hundred"] if hundreds else []
    if rest:
        parts += (["and"] if hundreds else []) + [_under_hundred(rest)]
    return " ".join(parts)


def number_in_words(n: int) -> str:
    """61880 -> 'Sixty-One thousand Eight hundred and Eighty' (numbers capitalised, the scale words in lower case)."""
    if n == 0:
        return "Zero"
    groups: list[int] = []
    while n:
        n, rest = divmod(n, 1000)
        groups.append(rest)
    parts = []
    for scale, group in reversed(list(enumerate(groups))):
        if not group:
            continue
        text = _under_thousand(group)
        if scale == 0 and group < 100 and len(groups) > 1:
            text = f"and {text}"
        parts.append(f"{text} {_SCALES[scale]}".strip())
    return " ".join(parts)


def amount_in_words(amount: Decimal) -> str:
    """'Sixty-One thousand Eight hundred and Eighty only.' (paisa are added as 'and Fifty paisa' when there are any)."""
    value = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "Minus " if value < 0 else ""
    rupees, paisa = divmod(int(abs(value) * 100), 100)
    text = number_in_words(rupees) + (f" and {number_in_words(paisa)} paisa" if paisa else "")
    return f"{sign}{text} only."


def _rupees(amount: Decimal) -> str:
    """'61,880' for whole rupees, '61,880.50' otherwise."""
    return f"{amount:,.0f}" if amount == amount.to_integral_value() else f"{amount:,.2f}"


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f") if value else "0"


# ---- payslip figures shared by the salary reports -------------------------------------------------------------------


@dataclass
class Figures:
    """The money columns of one payslip. Days before joining and after leaving are not earned, so they lower the gross pay instead of counting as deductions."""

    monthly: Decimal
    days: Decimal
    earned: Decimal
    ot_hours: Decimal
    ot_amount: Decimal
    arrears: Decimal
    other_allowance: Decimal
    gross_pay: Decimal
    loan: Decimal
    other_deduction: Decimal
    total_deduction: Decimal
    net: Decimal


def figures(slip: Payslip, salary: EmployeeSalary | None) -> Figures:
    earnings, additions, deductions = _label_amounts(slip, "earnings"), _label_amounts(slip, "additions"), _label_amounts(slip, "deductions")
    earned = sum((v for label, v in earnings if label == "Basic Salary"), ZERO)
    allowances = sum((v for label, v in earnings if label != "Basic Salary"), ZERO)
    if not earned and not allowances:
        earned = slip.gross
    ot_hours, ot_amount = _overtime(slip)
    arrears = sum((v for label, v in additions if label.lower().startswith("pre increment")), ZERO)
    unearned = sum((v for label, v in deductions if label.lower().startswith(("pre joining", "post leaving"))), ZERO)
    loan = sum((v for label, v in deductions if label.lower().startswith("loan")), ZERO)
    gross_pay = slip.gross + slip.additions - unearned
    total_deduction = slip.deductions + slip.tax - unearned
    monthly = engine.money((slip.lines or {}).get("monthly_salary")) or (salary.monthly_gross if salary else slip.gross)
    # Everything that is neither basic nor overtime is an allowance (fixed allowances, arrears, bonuses ...), so the three columns add up to the gross pay.
    return Figures(monthly, _attendance_figure(slip, "paid_days"), earned, ot_hours, ot_amount, arrears, gross_pay - earned - ot_amount, gross_pay, loan, total_deduction - loan, total_deduction, slip.net)


def paid_days(slip: Payslip, employee: Employee, first: date, last: date) -> Decimal | None:
    """Paid Days of a payslip. A payslip made by Run Payroll stores them; one imported from FlowHCM has none, and showing 0 beside a full salary is wrong, so the days of the
    cycle the employee was employed are shown instead, less the days of an LWP / Absent deduction (that amount over a day's pay of 1/30 of the gross, to the nearest half day).
    None when the days cannot be told (a post-leaving deduction without a leaving date here)."""
    stored = _attendance_figure(slip, "paid_days")
    if stored or (slip.lines or {}).get("attendance"):
        return stored
    deductions = _label_amounts(slip, "deductions")
    if any(label.lower().startswith("post leaving") for label, _ in deductions):
        return None
    joined = leave_service.parse_day(employee.joining_date)
    days = Decimal(min(30, (last - joined).days + 1) if joined and joined > first else 30)  # a month worked from its first day is 30 paid days, whatever the cycle has
    cut = sum((v for label, v in deductions if label.lower().startswith(("lwp", "absent"))), ZERO)
    if cut and slip.gross:
        days -= (cut / (slip.gross / 30) * 2).quantize(Decimal(1), rounding=ROUND_HALF_UP) / 2
    return max(days, ZERO)


def _sorted_slips(ctx: Ctx) -> list[tuple[Payslip, Employee]]:
    return sorted(payslips(ctx), key=lambda pair: (pair[0].year, pair[0].month, pair[1].code, pair[0].id))


# ---- Payslips -------------------------------------------------------------------------------------------------------


TAX_TITLES = ("income tax", "tax", "tax deduction")  # deduction titles that are income tax under another name; the payslip prints them as its one Income Tax line


def payslip_document(slip: Payslip, e: Employee, first: date, last: date) -> dict:
    """One payslip as a page (the same page the Payslips report and the payslip dialog show): employee box, Earning / Deduction / Total Years To Date columns, net payment in figures and words."""
    figure = figures(slip, None)
    days = paid_days(slip, e, first, last)
    earning = [[label, _rupees(value)] for label, value in _label_amounts(slip, "earnings") + _label_amounts(slip, "additions")]  # whole rupees print without paisa, as FlowHCM does
    # One Income Tax line: fold every deduction that is tax by its title (TAX_TITLES, e.g. a Deduction request "Tax Deduction") into slip.tax so the column never lists tax twice.
    deduction: list[list[str]] = []
    tax_on_slip = engine.money(slip.tax)
    other_tax = False  # a deduction with its own tax title and an amount
    for label, value in _label_amounts(slip, "deductions"):
        if label.lower().startswith(("pre joining", "post leaving")):
            continue
        title = re.sub(r"^Deduction:\s*", "", label, flags=re.I)
        if title.strip().lower() in TAX_TITLES:
            tax_on_slip += value
            continue
        other_tax = other_tax or bool(value and re.search(r"\btax\b", title, flags=re.I))
        deduction.append([title, _rupees(value)])
    # No empty "Income Tax 0" beside another tax that has an amount (any title with the word "tax", e.g. "Extra Tax", "Income Tax Oct-26").
    if tax_on_slip or not other_tax:
        deduction.append(["Income Tax", _rupees(tax_on_slip)])
    loan = engine.money((engine.legacy_loan_figures(slip) or {}).get("balance"))
    to_date = [["Loan Balance", _rupees(loan)]] if loan > 0 else []
    title = f"Payslip For the Month of {_month_text(slip.year, slip.month)}" + (" (Final Settlement)" if slip.payslip_type == "FnF" else "")
    return {
        "title": title,
        "setup": slip.payroll_setup,  # the report page prints the logo of this payroll setup on the payslip
        "subtitle": f"From {first.strftime('%d-%B-%Y')} to {last.strftime('%d-%B-%Y')}",
        "sections": [
            {"type": "kv", "columns": 3, "style": "grid", "pairs": [  # three columns as FlowHCM prints them; a blank pair leaves a gap
                ["Employee Code", e.code], ["Employee Name", e.name], ["Station", e.station],
                ["Department", dept(e)], ["Sub Department", e.sub_department], ["Employee Group", e.employee_group],
                ["Designation", e.designation], ["Cnic No", e.cnic], ["", ""],
                ["Employee Status", e.employment_status], ["Joining Date", _day(e.joining_date)], ["Paid Days", "--" if days is None else _plain(days)],
                ["Vendor", e.vendor],
            ]},
            {"type": "split", "columns": [
                {"title": "Earning", "rows": earning, "total": ["Total Earning", _rupees(figure.gross_pay)]},
                {"title": "Deduction", "rows": deduction, "total": ["Total Deduction", _rupees(figure.total_deduction)]},
                {"title": "Total Years To Date", "heading": "Loan Balances", "rows": to_date, "total": ["-", _rupees(loan) if loan > 0 else "-"]},
            ]},
            {"type": "lines", "rows": [["Net Payment", f"Rs {_rupees(slip.net)}/-"], ["Amount In Words", amount_in_words(slip.net).rstrip(".")]]},
        ],
    }


@report("payslip")
def payslip_documents(ctx: Ctx) -> Result:
    """One payslip page per employee and month."""
    cycles = _Cycles(ctx)
    documents = [payslip_document(slip, e, *cycles.of(slip.payroll_setup, slip.year, slip.month)) for slip, e in _sorted_slips(ctx)]
    return Result("Payslips", ["S#", "Employee"], [], documents=documents)


# ---- Payroll Analysis -----------------------------------------------------------------------------------------------


@report("payrollanalysis")
def payroll_analysis(ctx: Ctx) -> Result:
    """One line per employee; for every month of the range Allowance, Deduction and Total Salary (net), then a Total of the nets. Show Tax Details splits income tax out of Deduction."""
    months = ctx.months()
    method = ctx.get("payment_method")
    tax_on = ctx.on("show_tax_details")
    width = 4 if tax_on else 3
    salaries = _salaries(ctx)
    grid: dict[int, dict[tuple[int, int], list[Decimal]]] = defaultdict(dict)
    people: dict[int, Employee] = {}
    for slip, e in payslips(ctx, months):
        if method and _details(salaries.get(e.id)).get("paymentMethod") != method:
            continue
        cell = grid[e.id].setdefault((slip.year, slip.month), [ZERO] * width)
        cell[0] += slip.gross + slip.additions
        if tax_on:
            cell[1] += slip.deductions
            cell[2] += slip.tax
            cell[3] += slip.net
        else:
            cell[1] += slip.deductions + slip.tax
            cell[2] += slip.net
        people[e.id] = e
    lined: list[tuple[Employee, list[str]]] = []
    for e in sorted(people.values(), key=lambda p: (p.code, p.name)):
        details = f"Station : {e.station or '--'} / Department : {dept(e) or '--'} / Group : {e.employee_group or '--'} / Designation : {e.designation or '--'}"
        cells = [num(value) for month in months for value in grid[e.id].get(month, [ZERO] * width)]
        total_net = sum((grid[e.id].get(month, [ZERO] * width)[-1] for month in months), ZERO)
        lined.append((e, [e.code, e.name, details, str(_details(salaries.get(e.id)).get("paymentMethod") or "--"), e.account_status, *cells, num(total_net)]))
    ordered, headers = _group_headers(ctx, lined)
    table = numbered(ordered)
    month_labels = ["Allowance", "Deduction", *(["Tax"] if tax_on else []), "NetSalary"]
    if ordered:
        money_width = len(months) * width + 1
        sums = [sum((engine.money(row[5 + at]) for row in ordered), ZERO) for at in range(money_width)]
        table.append(["", "Grand Total", "", "", "", "", *[num(v) for v in sums]])
    columns = ["S#", "Code", "Name", "Details", "Payment Method", "Status", *month_labels * len(months), "Total"]
    spans = [("", 6), *[(f"{MONTHS[m - 1]}|{y}", width) for y, m in months], ("Total", 1)]
    first, last = months[0], months[-1]
    return Result("Payroll Analysis", columns, table, subtitle=f"Payroll Analysis From {_month_text(first[0], first[1])} - {_month_text(last[0], last[1])}", headers=headers, spans=spans)


# ---- Salary Payout --------------------------------------------------------------------------------------------------


@report("salarypayoutreport")
def salary_payout(ctx: Ctx) -> Result:
    """The net salary to pay per bank (Salary Setup > bank); employees without a bank are 'Un mapped'."""
    year, month = _first_month(ctx)
    salaries = _salaries(ctx)
    amount: dict[str, Decimal] = defaultdict(Decimal)
    people: dict[str, int] = defaultdict(int)
    for slip, e in payslips(ctx, [(year, month)]):
        bank = str(employer_banks.paid_to(e, _details(salaries.get(e.id))).get("bank") or "").strip() or "Un mapped"
        amount[bank] += slip.net
        people[bank] += 1
    banks = sorted(amount, key=lambda name: (name == "Un mapped", name.lower()))
    counts = "No: Of Employees" in ctx.extras
    columns = ["Mode of Payment", "Amount", *(["No: Of Employees"] if counts else [])]
    rows = [[bank, num(amount[bank]), *([str(people[bank])] if counts else [])] for bank in banks]
    if rows:
        rows.append(["Total", num(sum(amount.values(), ZERO)), *([str(sum(people.values()))] if counts else [])])
    title = f"Salary Payout Report For The Month Of {_month_text(year, month)}"
    return Result(title, columns, rows, subtitle=f"For The Month Of {_month_text(year, month)}", footer=["Prepared By:______________________", "Approved by:______________________"] if rows else [])


# ---- Salary Report and Salary Sheet ---------------------------------------------------------------------------------

REPORT_COLUMNS = ["S#", "Employee Code", "Employee Name", "Department", "Sub Department", "Designation", "Station", "Employee Group", "Employee Bank", "Account Title", "Account No", "Joining Date",
                  "Payment Method", "Employer Bank", "CNIC No", "Monthly Salary", "Attendance Days", "Earned Basic", "OT Hours", "OT Amount", "Other Allowance", "Gross Pay", "Loan",
                  "Other Deduction", "Total Deduction", "Net Pay"]
REPORT_TOTALS = ["Monthly Salary", "Earned Basic", "OT Hours", "OT Amount", "Other Allowance", "Gross Pay", "Loan", "Other Deduction", "Total Deduction", "Net Pay"]


@report("salaryreport")
def salary_report(ctx: Ctx) -> Result:
    """The salary breakup of one month: salary, attendance days, earned basic, overtime, allowances, gross pay, deductions and net pay, with the employee's bank details."""
    year, month = _first_month(ctx)
    salaries = _salaries(ctx)
    accounts = employer_banks.accounts(ctx.db)
    rows = []
    for slip, e in sorted(payslips(ctx, [(year, month)]), key=lambda pair: (pair[1].code, pair[0].id)):
        salary = salaries.get(e.id)
        details, f = employer_banks.paid_to(e, _details(salary)), figures(slip, salary)
        rows.append([
            e.code, e.name, dept(e), e.sub_department, e.designation, e.station, e.employee_group, str(details.get("bank") or profile(e, "Bank")), str(details.get("accountTitle") or profile(e, "AccountTitle")),
            str(details.get("accountNo") or profile(e, "AccountNo")), _day(e.joining_date), str(details.get("paymentMethod") or "--"), employer_banks.bank_name(accounts, processing_entity(e, salary), details) or "--", e.cnic or "--",
            num(f.monthly), num(f.days), num(f.earned), num(f.ot_hours), num(f.ot_amount), num(f.other_allowance), num(f.gross_pay), num(f.loan), num(f.other_deduction), num(f.total_deduction), num(f.net),
        ])
    table = numbered(rows)
    if rows:
        index = {name: REPORT_COLUMNS.index(name) - 1 for name in REPORT_TOTALS}
        total = ["Total"] + [""] * (len(REPORT_COLUMNS) - 2)
        for name, at in index.items():
            total[at] = num(sum((engine.money(r[at]) for r in rows), ZERO))
        table.append(["", *total])
    return Result("Salary Report", REPORT_COLUMNS, table, subtitle=f"For Month Of {_month_text(year, month)}")


@report("salarysheet")
def salary_sheet(ctx: Ctx) -> Result:
    """The month's salary sheet: employee and payment method, the arrears and other allowances, loan / other / total deductions and the net pay."""
    year, month = _first_month(ctx)
    salaries = _salaries(ctx)
    rows = []
    for slip, e in sorted(payslips(ctx, [(year, month)]), key=lambda pair: (pair[1].code, pair[0].id)):
        salary = salaries.get(e.id)
        f = figures(slip, salary)
        rows.append([e.code, e.name, str(_details(salary).get("paymentMethod") or "--"), num(f.arrears), num(f.other_allowance - f.arrears), num(f.loan), num(f.other_deduction), num(f.total_deduction), num(f.net)])
    table = numbered(rows)
    if rows:
        table.append(["", "Total", "", "", *[num(sum((engine.money(r[at]) for r in rows), ZERO)) for at in range(3, 9)]])
    columns = ["S#", "Employee Code", "Employee Name", "Payment Method", "Pre Increment Arrears", "Other Allowance", "Loan", "Other Deduction", "Total Deduction", "Net Pay"]
    spans = [("BASIC DATA", 4), ("ALLOWANCES", 2), ("DEDUCTIONS", 3), ("", 1)]
    return Result("Salary Sheet", columns, table, subtitle=f"{_company(ctx)} | For Month Of {_month_text(year, month)}", spans=spans)


# ---- Social Security ------------------------------------------------------------------------------------------------

SOCIAL_EXTRAS = {
    "Job Type": lambda e: e.employment_status, "Gender": lambda e: profile(e, "Gender"), "Mobile No": lambda e: profile(e, "MobileNo"), "Father Name": lambda e: profile(e, "FatherName"),
    "Date Of Birth": lambda e: _day(e.birthday), "Date Of Joining": lambda e: _day(e.joining_date),
}
SOCIAL_NOT_STORED = ("Skill Level", "Wage Type", "Employee Contribution", "Employer Contribution")


@report("socialsecurityreport")
def social_security(ctx: Ctx) -> Result:
    """Employees with a Social Security number (Employee > Government Registration), their CNIC, entry date and gross salary. 'Include Employees Without Number' lists the others with --."""
    setup = ctx.chosen("payroll_setup")
    salaries = _salaries(ctx)
    people = [e for e in ctx.employees if not setup or (salaries.get(e.id) and salaries[e.id].payroll_setup in setup)]
    numbered_people = [e for e in people if profile(e, "SocialSecurityNo").strip()]
    everyone = "Include Employees Without Number" in ctx.extras
    if not numbered_people and not everyone:
        return Result("Social Security Report", [], [], supported=False,
                      note=f"None of the {len(people)} employees has a Social Security number stored, so there is nothing to list. Enter it in Employee > Government Registration or load it from an export from FlowHCM.")
    chosen = [name for name in SOCIAL_EXTRAS if name in ctx.extras]
    rows = []
    for e in sorted(people if everyone else numbered_people, key=lambda p: p.code):
        salary = salaries.get(e.id)
        rows.append([e.code, e.name, e.designation, e.cnic or "--", profile(e, "SocialSecurityNo").strip() or "--", _day(profile(e, "SocialSecurityEntryDate")), num(salary.monthly_gross if salary else 0),
                     *[SOCIAL_EXTRAS[name](e) or "--" for name in chosen]])
    ignored = [name for name in SOCIAL_NOT_STORED if name in ctx.extras]
    note = f"{len(numbered_people)} of {len(people)} employees have a Social Security number." + (f" Not stored, so not shown: {', '.join(ignored)}." if ignored else "")
    return Result("Social Security Report", ["S#", "Employee Code", "Employee Name", "Designation", "CNIC", "Social Security No", "Entry Date", "Gross Salary", *chosen], numbered(rows), note=note)


# ---- Short / Excess Time Adjustment ---------------------------------------------------------------------------------


def _signed_clock(minutes: int) -> str:
    return f"{'-' if minutes < 0 else ''}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


@report("shortTimededReport")
def short_excess_time(ctx: Ctx) -> Result:
    """Per employee and day worked: scheduled time (the shift length) against worked time. Only days where they differ are listed, with a total line per employee.
    Short time is scheduled minus worked, excess time worked minus scheduled, Adjusted is excess minus short. Absent days, holidays and leave are not short time."""
    start, end = ctx.period()
    joined = {e.id: leave_service.parse_day(e.joining_date) for e in ctx.employees}
    by_employee: dict[int, list[tuple[date, int, int]]] = defaultdict(list)
    for e, day, _plan, punch, result in day_rows(ctx):
        if (joined[e.id] and day < joined[e.id]) or not punch or not result.worked:
            continue
        if not result.status.startswith("Present") or "Holiday" in result.status:
            continue
        if not (result.schedule_in and result.schedule_out and att.valid_time(result.schedule_in) and att.valid_time(result.schedule_out)):
            continue
        planned = (att._minutes(result.schedule_out) - att._minutes(result.schedule_in)) % 1440 or 1440
        if result.worked != planned:
            by_employee[e.id].append((day, planned, result.worked))
    rows: list[list[str]] = []
    count = 0
    for e in sorted((p for p in ctx.employees if p.id in by_employee), key=lambda p: (p.code, p.name)):
        sched = worked = short = excess = 0
        for day, planned, done in sorted(by_employee[e.id]):
            count += 1
            gap = done - planned
            rows.append([str(count), e.code, e.name, fmt(day), _signed_clock(planned), _signed_clock(done), _signed_clock(max(0, -gap)), _signed_clock(max(0, gap)), _signed_clock(gap)])
            sched, worked, short, excess = sched + planned, worked + done, short + max(0, -gap), excess + max(0, gap)
        rows.append(["", "Total", e.name, "", _signed_clock(sched), _signed_clock(worked), _signed_clock(short), _signed_clock(excess), _signed_clock(excess - short)])
    return Result("Short/Excess Time Adjustment Report", ["S#", "Employee Code", "Employee Name", "Date", "Scheduled", "Worked", "Short Time", "Excess Time", "Adjusted"], rows,
                  subtitle=f"Dates From: {fmt(start)} to {fmt(end)}", note="Days worked exactly as scheduled are not listed.")


# ---- Overtime -------------------------------------------------------------------------------------------------------


def _clock_hours(hours: Decimal) -> str:
    seconds = int((hours * 3600).to_integral_value(ROUND_HALF_UP))
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _hours_text(hours: Decimal, clock: bool) -> str:
    return _clock_hours(hours) if clock else num(hours)


def _approved_overtime(ctx: Ctx) -> list[tuple[Employee, date, dict[str, Any]]]:
    """Approved overtime requests (Overtime Request screen) of the filtered employees."""
    by_id = {str(e.id): e for e in ctx.employees}
    out = []
    for row in ctx.db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{OVERTIME_SCREEN}", ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        e = by_id.get(str(data.get("employeeId")))
        values = data.get("values") or {}
        day = leave_service.parse_day(str(values.get("Date") or ""))
        if e is not None and day is not None and row.status in engine.APPROVED:
            out.append((e, day, values))
    return out


def _request_hours(values: dict[str, Any]) -> list[Decimal]:
    return [engine.money(values.get(key)) for _label, key in OVERTIME_TYPES]


def _payslip_overtime(ctx: Ctx, months: list[tuple[int, int]]) -> list[tuple[Payslip, Employee, Decimal, Decimal]]:
    """(payslip, employee, hours, amount) of the payslips that carry overtime, from their 'Overtime' lines or the hours recorded with the attendance figures."""
    out = []
    for slip, e in payslips(ctx, months):
        hours, amount = _overtime(slip)
        if hours or amount:
            out.append((slip, e, hours, amount))
    return out


@report("manualovertimeanalysis")
def overtime_analysis(ctx: Ctx) -> Result:
    """Overtime hours per employee and day by type (weekday, holiday, gazetted, special) from the approved Overtime Requests. Overtime that only a payslip carries (no request in its pay cycle)
    is listed once for the month. 'HH:MM:SS' shows hours as hh:mm:ss instead of decimal hours."""
    start, end = ctx.period()
    clock = ctx.on("hh_mm_ss")
    cycles = _Cycles(ctx)
    requests = _approved_overtime(ctx)
    per_day: dict[tuple[int, date], list[Any]] = {}
    for e, day, values in requests:
        if not start <= day <= end:
            continue
        slot = per_day.setdefault((e.id, day), [e, [ZERO] * 4, []])
        slot[1] = [a + b for a, b in zip(slot[1], _request_hours(values))]
        if values.get("Description"):
            slot[2].append(str(values["Description"]))
    rows: list[tuple[str, date, list[str], Decimal]] = []
    for (_eid, day), (e, hours, notes) in per_day.items():
        total = sum(hours, ZERO)
        rows.append((e.code, day, [e.code, e.name, fmt(day), *[_hours_text(h, clock) for h in hours], _hours_text(total, clock), "; ".join(notes)], total))
    for slip, e, hours, amount in _payslip_overtime(ctx, ctx.months()):
        first, last = cycles.of(slip.payroll_setup, slip.year, slip.month)
        if any(who.id == e.id and first <= day <= last for who, day, _v in requests):
            continue
        rows.append((e.code, last, [e.code, e.name, f"{_month_text(slip.year, slip.month)} (payslip)", "--", "--", "--", "--", _hours_text(hours, clock) if hours else "--", f"Paid on the payslip: {num(amount)}"], hours))
    rows.sort(key=lambda r: (r[0], r[1]))
    table = numbered([r[2] for r in rows])
    if rows:
        table.append(["", "Total", "", "", "", "", "", "", _hours_text(sum((r[3] for r in rows), ZERO), clock), ""])
    columns = ["S#", "Employee Code", "Employee Name", "Date", "Weekday Hours", "Holiday Hours", "Gazetted Hours", "Special Hours", "Total Hours", "Description"]
    return Result("Manual Overtime Analysis", columns, table, subtitle=f"Dates From: {fmt(start)} to {fmt(end)}", note="From approved Overtime Requests and the overtime lines of payslips.")


@report("overtimepayoutreport")
def overtime_payout(ctx: Ctx) -> Result:
    """Overtime per employee for a pay cycle: approved Overtime Request hours x hourly rate x the 'times' set in Salary Setup (or the fixed rate), exactly as Process Payroll adds it.
    'Paid In Payslip' shows the overtime already on the month's payslip."""
    year, month = _first_month(ctx)
    clock, breakup = ctx.on("hh_mm_ss"), ctx.on("ot_breakup")
    salaries, cycles = _salaries(ctx), _Cycles(ctx)
    settings: dict[str, dict[str, Any]] = {}
    hours_by: dict[int, list[Decimal]] = {}
    people: dict[int, Employee] = {}
    for e, day, values in _approved_overtime(ctx):
        salary = salaries.get(e.id)
        first, last = cycles.of(salary.payroll_setup if salary else "", year, month)
        if first <= day <= last:
            hours_by[e.id] = [a + b for a, b in zip(hours_by.get(e.id, [ZERO] * 4), _request_hours(values))]
            people[e.id] = e
    paid: dict[int, Decimal] = defaultdict(Decimal)
    for _slip, e, _hours, amount in _payslip_overtime(ctx, [(year, month)]):
        paid[e.id] += amount
        people[e.id] = e
    notes: list[str] = []
    lined: list[tuple[Employee, list[str]]] = []
    figures_by: list[list[Decimal]] = []
    for e in sorted(people.values(), key=lambda p: (p.code, p.name)):
        salary = salaries.get(e.id)
        hours = hours_by.get(e.id, [ZERO] * 4)
        total = sum(hours, ZERO)
        rate = amount = monthly = ZERO
        times = "--"
        if salary:
            setup = salary.payroll_setup
            config = settings.setdefault(setup, engine.settings(ctx.db, setup))
            first, last = cycles.of(setup, year, month)
            gross = engine.r2(engine.money(salary.monthly_gross))
            basic = engine.r2(gross * engine.money(config.get("basicPercent") or 100) / 100)
            hourly = engine.per_day_salary(gross, basic, config, (last - first).days + 1) / (engine.money(config.get("otHours") or 8) or Decimal(8))
            details = salary.details or {}
            fixed = details.get("wdOtRate") == "Fixed Amount"
            rate = engine.money(details.get("otFixedRate")) if fixed else hourly * (engine.money(details.get("otTimes") or 1) or 1)
            times = "Fixed" if fixed else _plain(engine.money(details.get("otTimes") or 1) or Decimal(1))
            monthly = gross
            if config.get("calculateOvertime", "Yes") == "Yes":
                amount = engine.r2(total * rate)
            elif total:
                notes.append(f"Payroll setup {setup} does not calculate overtime, so its amount is 0.")
        extra = [value for name, value in (("Station", e.station), ("Department", dept(e)), ("Sub Department", e.sub_department)) if name in ctx.extras]
        shown = [_hours_text(h, clock) for h in hours] if breakup else [_hours_text(total, clock)]
        lined.append((e, [e.code, e.name, *extra, num(monthly), num(engine.r2(rate)), times, *shown, num(amount), num(paid.get(e.id, ZERO))]))
        figures_by.append([*(hours if breakup else [total]), amount, paid.get(e.id, ZERO)])
    ordered, headers = _group_headers(ctx, lined)
    table = numbered(ordered)
    hour_columns = [f"{label} Hours" for label, _key in OVERTIME_TYPES] if breakup else ["OT Hours"]
    columns = ["S#", "Employee Code", "Employee Name", *[n for n in ("Station", "Department", "Sub Department") if n in ctx.extras], "Monthly Salary", "Hourly Rate", "Times Per Hour Salary", *hour_columns, "OT Amount", "Paid In Payslip"]
    if ordered:
        sums = [sum((row[at] for row in figures_by), ZERO) for at in range(len(hour_columns) + 2)]
        shown = [*[_hours_text(v, clock) for v in sums[:-2]], num(sums[-2]), num(sums[-1])]
        table.append(["", "Total", *[""] * (len(columns) - 2 - len(shown)), *shown])
    return Result("Overtime Payout Report", columns, table, subtitle=f"For The Month Of {_month_text(year, month)}", headers=headers, note=" ".join(dict.fromkeys(notes)))


# ---- Daily wages ----------------------------------------------------------------------------------------------------


def _ot_rate(hourly: Decimal, details: dict[str, Any], key: str) -> Decimal:
    if details.get(key) == "Fixed Amount":
        return engine.money(details.get("otFixedRate"))
    return engine.r2(hourly * (engine.money(details.get("otTimes") or 1) or 1))


def _minutes(value: int) -> Decimal:
    return engine.r2(Decimal(value) / Decimal(60))


def _daily_wages(ctx: Ctx, extras: set[str] | None) -> Result:
    """Daily wage and overtime from the monthly salary (per-day method) and the hours of attendance in the chosen period."""
    start, end = ctx.period()
    salaries, cycles, settings = _salaries(ctx), _Cycles(ctx), {}
    hours_by: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO, ZERO])  # weekday, holiday, gazetted, special
    holidays = leave_service.holidays(ctx.db)
    for e, _day, _plan, _punched, result in day_rows(ctx):
        if result.status == "Present":
            hours_by[e.id][0] += _minutes(result.worked)
        elif result.status == "Present On Holiday":
            hours_by[e.id][2 if _day in holidays else 1] += _minutes(result.worked)
    lined: list[tuple[Employee, list[str]]] = []
    money_by: list[list[Decimal]] = []
    show_details = extras is None or "Details" in extras
    show_wage = extras is None or "Daily Wage Amount" in extras
    show_hourly = extras is None or "Daily Hourly Rate" in extras
    show_rates = extras is None or "Overtime Rates" in extras
    show_worked = extras is None or "Worked Hours" in extras
    show_total_hours = extras is None or "Total Hours" in extras
    wanted = [p for p in ctx.employees if p.id in hours_by or ((salaries.get(p.id).salary_type if salaries.get(p.id) else "") or "").lower().startswith(("daily", "hourly"))]
    for e in sort_rows(ctx, wanted):
        salary = salaries.get(e.id)
        details = _details(salary)
        setup = salary.payroll_setup if salary else ""
        config = settings.setdefault(setup, engine.settings(ctx.db, setup))
        first, last = cycles.of(setup, start.year, start.month)
        gross = engine.r2(engine.money(salary.monthly_gross if salary else 0))
        basic = engine.r2(gross * engine.money(config.get("basicPercent") or 100) / 100)
        daily = engine.r2(engine.per_day_salary(gross, basic, config, (last - first).days + 1))
        hourly = engine.r2(daily / (engine.money(config.get("otHours") or 8) or Decimal(8))) if daily else ZERO
        rates = [_ot_rate(hourly, details, key) for key in ("wdOtRate", "holidayOtRate", "ghOtRate", "shOtRate")]
        hours = hours_by.get(e.id, [ZERO, ZERO, ZERO, ZERO])
        ot_hours = hours[1] + hours[2] + hours[3]
        wage_total = engine.r2(hours[0] * hourly)
        ot_total = engine.r2(sum((hours[i] * rates[i] for i in (1, 2, 3)), ZERO))
        details_text = f"Station : {e.station or '--'} / Department : {dept(e) or '--'} / Group : {e.employee_group or '--'} / Designation : {e.designation or '--'}"
        cells = [e.code, e.name]
        if show_details:
            cells.append(details_text)
        if show_wage:
            cells.append(num(daily))
        if show_hourly:
            cells.append(num(hourly))
        if show_rates:
            cells.extend(num(rate) for rate in rates)
        if show_worked:
            cells.extend(num(h) for h in hours)
        if show_total_hours:
            cells.extend([num(hours[0]), num(ot_hours)])
        cells.extend([num(wage_total), num(ot_total), num(wage_total + ot_total)])
        lined.append((e, cells))
        money_by.append([wage_total, ot_total, wage_total + ot_total])
    ordered, headers = _group_headers(ctx, lined)
    table = numbered(ordered)
    columns = ["S#", "Code", "Name"]
    spans: list[tuple[str, int]] = [("", 3)]
    if show_details:
        columns.append("Details"); spans[0] = ("", spans[0][1] + 1)
    if show_wage:
        columns.append("Daily Wage Amount"); spans.append(("Daily Wage Amount", 1))
    if show_hourly:
        columns.append("Daily Hourly Rate"); spans.append(("Daily Hourly Rate", 1))
    if show_rates:
        columns.extend(["WeekDay OT Rate", "Holiday OT Rate", "Gazetted Holiday OT Rate", "Holiday OT Rate"])
        spans.append(("Overtime Rates", 4))
    if show_worked:
        columns.extend(["WeekDay OT Hours", "Holiday OT Hours", "Gazetted Holiday OT Hours", "Holiday OT Hours"])
        spans.append(("Worked Hours", 4))
    if show_total_hours:
        columns.extend(["WeekDay OT Hours", "OT Hours"])
        spans.append(("Total Hours", 2))
    columns.extend(["Total Daily Wage Amount", "Total OT Amount", "Total Salary"])
    spans.append(("Total Amount", 3))
    if ordered:
        lead = len(columns) - 3
        table.append(["", "Grand Total", *[""] * (lead - 2), *[num(sum((row[at] for row in money_by), ZERO)) for at in range(3)]])
    return Result("Daily Wages Summary" if extras is not None else "Daily Wages By Attendance", columns, table,
                  subtitle=f"From {fmt(start)} To {fmt(end)}", headers=headers, spans=spans,
                  note="Daily and hourly amounts are worked out from the monthly salary (the per-day method of the payroll setup) and the hours of attendance.")


@report("dailywagesbyattendance")
def daily_wages_by_attendance(ctx: Ctx) -> Result:
    return _daily_wages(ctx, None)


@report("dailywagessummary")
def daily_wages_summary(ctx: Ctx) -> Result:
    return _daily_wages(ctx, ctx.extras)

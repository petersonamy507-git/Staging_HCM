"""Reports: payroll lists (allowance, deduction, advance salary, reimbursement, overtime, loans, provident fund, voluntary pension, salary distribution).

Each provider registers with @report and replaces the first version in reports.py. What was wrong there:
- From/To Date default to today in the form, so every request report was cut to the requests dated today: an untouched pair of default dates now means "all dates".
- The Overtime Request report sent its own Status filter under the key `status`, which the API reads as the *employee* status: it is now `request_status`.
- Loans, allowances and deductions that were loaded from the previous system's Payroll Summary / Salary Sheet exist only as payslip lines (and the `loan` figures of the
  payslip), never as requests: they are now read from those lines. Lines of payslips made by Process Payroll are not read again, because they were built from requests
  and recurring lists that these reports already list.
Nothing is estimated: a report without a source says so and shows "No Record Found".
"""

from __future__ import annotations

import calendar
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable

from sqlalchemy import select

from app.models import Employee, EmployeeSalary, ListRecord, Payslip
from app.services import attendance as att
from app.services import leave as leave_service
from app.services import payroll as engine
from app.services.reports import MONTHS, Ctx, ReportError, Result, _overtime, dept, fmt, num, numbered, records, report

# Report ids in this module that need the payroll permission (salary data).
PAYROLL_IDS: set[str] = {
    "allowancereport", "advancesalaryreport", "deduction", "loanreport", "LoanLedgerReport", "loanSchedule", "OvertimeDetailReport", "manualovertimereport", "overtimereport",
    "OverTimeRequestForAllEmployeesReport", "pfledger", "providentfundsreport", "reimbursement", "salaryDistributionReport", "VoluntaryPensionSchemeReport",
}

IMPORT_ACTOR = "Legacy import"  # the marker app.services.report_import puts on payslips it loads
ZERO = Decimal(0)
PERSON = ["Employee Code", "Employee Name", "Station", "Department", "Group", "Designation"]
Window = tuple[date | None, date | None]
NO_WINDOW: Window = (None, None)
SOURCE_REQUEST, SOURCE_RECURRING, SOURCE_PAYSLIP = "Request", "Recurring setup", "Payslip"


# ---- shared helpers ------------------------------------------------------------------------------------------------


def _person(e: Employee) -> list[str]:
    return [e.code, e.name, e.station, dept(e), e.employee_group, e.designation]


def _period(year: int, month: int) -> str:
    return f"{MONTHS[month - 1]} {year}"


def _shown(day: date | None, raw: Any = "") -> str:
    return fmt(day) if day else str(raw or "--")


def _imported(slip: Payslip) -> bool:
    """A payslip loaded from the previous system's export (it has no requests behind it), not one made by Process Payroll."""
    return slip.created_by == IMPORT_ACTOR or "loan" in (slip.lines or {})


def _amounts(slip: Payslip, key: str) -> list[tuple[str, Decimal]]:
    return [(str(label), engine.money(amount)) for label, amount in ((slip.lines or {}).get(key) or [])]


def _window(ctx: Ctx) -> Window:
    """From/To Date of the form. The untouched default (both today) means every date, because the form pre-fills them."""
    start, end = ctx.day("from_date"), ctx.day("to_date")
    if start and end and end < start:
        raise ReportError("To Date cannot be before From Date.")
    if start and end and start == end == ctx.today:
        return NO_WINDOW
    return start, end


def _months_window(ctx: Ctx) -> Window:
    months = ctx.months()
    first, last = months[0], months[-1]
    return date(first[0], first[1], 1), date(last[0], last[1], calendar.monthrange(*last)[1])


def _inside(day: date | None, window: Window) -> bool:
    if window == NO_WINDOW:
        return True
    return day is not None and (window[0] is None or day >= window[0]) and (window[1] is None or day <= window[1])


def _slip_inside(year: int, month: int, window: Window) -> bool:
    return (window[0] is None or date(year, month, calendar.monthrange(year, month)[1]) >= window[0]) and (window[1] is None or date(year, month, 1) <= window[1])


def _scoped(ctx: Ctx) -> list[Employee]:
    """The employees of the filters, narrowed to one payroll setup when the form names one."""
    setup = ctx.chosen("payroll_setup")
    if not setup:
        return ctx.employees
    chosen = {row.employee_id for row in ctx.db.scalars(select(EmployeeSalary).where(EmployeeSalary.payroll_setup.in_(setup)))}
    return [e for e in ctx.employees if e.id in chosen]


def _slips(ctx: Ctx, window: Window = NO_WINDOW, months: set[tuple[int, int]] | None = None, approved_only: bool = False) -> list[tuple[Payslip, Employee]]:
    by_id = {e.id: e for e in ctx.employees}
    setup = ctx.chosen("payroll_setup")
    out = []
    for slip in ctx.db.scalars(select(Payslip).where(Payslip.employee_id.in_(list(by_id) or [0])).order_by(Payslip.year, Payslip.month, Payslip.id)):
        if slip.status == "Rejected" or (approved_only and slip.status not in engine.APPROVED) or (setup and slip.payroll_setup not in setup):
            continue
        if (months is not None and (slip.year, slip.month) not in months) or not _slip_inside(slip.year, slip.month, window):
            continue
        out.append((slip, by_id[slip.employee_id]))
    return out


def _requests(ctx: Ctx, screen: str, date_keys: tuple[str, ...] = ("Date",), window: Window = NO_WINDOW, statuses: Iterable[str] | None = engine.APPROVED,
              ) -> list[tuple[ListRecord, dict[str, Any], Employee, date | None]]:
    """Requests of `req:<screen>` for the filtered employees, in the given states (None = every state) and with a date inside the window."""
    by_id = {str(e.id): e for e in _scoped(ctx)}
    states = set(statuses) if statuses is not None else None
    out = []
    for row in ctx.db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{screen}", ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        employee = by_id.get(str(data.get("employeeId")))
        if employee is None or (states is not None and row.status not in states):
            continue
        values = data.get("values") or {}
        day = next((leave_service.parse_day(str(values.get(key))) for key in date_keys if values.get(key)), None)
        if _inside(day, window):
            out.append((row, values, employee, day))
    return out


def _listed(ctx: Ctx, screen: str) -> list[tuple[list[Any], Employee]]:
    """Rows of a per-employee payroll list ("Name (code)" in the first cell) that belong to the filtered employees; inactive rows are left out."""
    by_code = {e.code: e for e in _scoped(ctx)}
    by_name = {e.name: e for e in _scoped(ctx)}
    out = []
    for row in records(ctx.db, screen):
        cells = row.cells if isinstance(row.cells, list) else []
        if not cells or row.status == "Inactive":
            continue
        found = engine.CODE.search(str(cells[0]))
        employee = by_code.get(found.group(1).strip()) if found else by_name.get(str(cells[0]).strip())
        if employee is not None:
            out.append((cells, employee))
    return out


def _started(start_month: Any, start_year: Any, year: int, month: int) -> bool:
    """A recurring line with a start month/year only applies from then on ("None" = from the beginning)."""
    if str(start_year) in ("", "None") or str(start_month) in ("", "None"):
        return True
    names = list(calendar.month_name)
    return (int(engine.money(start_year)), names.index(str(start_month)) if str(start_month) in names else 1) <= (year, month)


def _total_row(width: int, sums: dict[int, Decimal]) -> list[str]:
    row = [""] * width
    row[1] = "Total"
    for at, value in sums.items():
        row[at] = num(value)
    return row


def _sum_row(columns: list[str], **values: str) -> list[str]:
    """The Total line: "Total" under the first column after S#, and the given cells under the named columns."""
    row = [""] * len(columns)
    row[1] = "Total"
    for name, value in values.items():
        row[columns.index(name.replace("_", " "))] = value
    return row


def _hours(value: Decimal, clock: bool) -> str:
    if clock:
        seconds = int((value * 3600).to_integral_value(rounding=ROUND_HALF_UP))
        return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return f"{value:.2f}"


def _either(ctx: Ctx, first: str, second: str) -> tuple[bool, bool]:
    """Two kind toggles: when both are off the report shows both kinds, never an empty page for a form that lets you tick nothing."""
    a, b = ctx.on(first), ctx.on(second)
    return (True, True) if not a and not b else (a, b)


def _note(source: str, rows: list, export: str) -> str:
    """The provenance of the figures; when nothing matches, what to ask FlowHCM for if it holds the data."""
    return f"{source}." + ("" if rows else f" Nothing matches these filters and dates. If FlowHCM holds this data it needs an export from FlowHCM: {export}.")


# ---- allowance and deduction (requests, recurring lists, payslip lines) ---------------------------------------------

# Lines of a payslip that are not allowances: the salary itself, the import's total column and the import's balancing "arrears" line.
NOT_ALLOWANCE = ("basic salary", "total allowances", "pre increment arrears", "adjustments")
# Deduction lines other than deductions in the Deduction Report's sense: attendance, loans, advances, funds and tax have reports of their own.
SYSTEM_DEDUCTION = ("absent", "absence", "missing", "lwp", "pre joining", "post leaving", "short time", "penalty", "sandwich", "advance salary", "provident fund", "pf loan",
                    "voluntary pension", "gratuity", "notice period")
ENGINE_PREFIXES = ("deduction:", "loan", "advance salary:", "absent / lwop", "allowance:", "bonus:", "commission:", "reimbursement:", "overtime", "leave encashment")


def _is_system_deduction(label: str) -> bool:
    lowered = label.lower().strip()
    return lowered in ("tax", "extra tax", "income tax", "other deductions") or lowered.startswith("loan") or any(needle in lowered for needle in SYSTEM_DEDUCTION)


def _adjustment_report(ctx: Ctx, title: str, screen: str, record_screen: str, type_key: str, kinds: tuple[str, str], taxable_key: str, source: str) -> Result:
    """Allowance / Deduction report: one-off requests, recurring lines of the employees and the lines of payslips loaded from the previous system."""
    window = _months_window(ctx)
    months = ctx.months()
    wanted = ctx.get("taxable")
    one_off, recurring = _either(ctx, *kinds)
    allowance = screen == "allowance"
    items: list[tuple[tuple, Employee, list[str], Decimal]] = []

    def keep(taxable: str) -> bool:
        return not wanted or taxable == wanted

    if one_off:
        for row, v, e, day in _requests(ctx, screen, ("Date",), window):
            taxable = str(v.get("IsTaxable") or "No")
            if keep(taxable):
                amount = engine.money(v.get("Amount"))
                items.append(((e.name, e.code, day or date.min, str(v.get("Title", ""))), e, [str(v.get("Title", "")), str(v.get(type_key) or "--"), _shown(day, v.get("Date")), taxable, num(amount), SOURCE_REQUEST], amount))
    recurring_titles: dict[int, set[str]] = defaultdict(set)
    for cells, e in _listed(ctx, record_screen):
        cells = [*cells, *[""] * 12]
        recurring_titles[e.id].update({str(cells[1]).lower(), str(cells[2]).lower()})
        if recurring:
            taxable = str(cells[6] if allowance else cells[4]) or "No"
            amount = engine.money(cells[3] if allowance else cells[5])
            for year, month in months:
                if keep(taxable) and amount and (not allowance or _started(cells[8], cells[9], year, month)):
                    items.append(((e.name, e.code, date(year, month, 1), str(cells[1])), e, [str(cells[1] or cells[2]), str(cells[2] or "--"), _period(year, month), taxable, num(amount), SOURCE_RECURRING], amount))
    if recurring and not wanted:
        # Lines the previous system's salary data carries: they have no taxable flag, so a Taxable choice leaves them out.
        for slip, e in _slips(ctx, window):
            if allowance:
                lines = [(label, value) for label, value in _amounts(slip, "earnings") if label.lower() not in NOT_ALLOWANCE]
            else:
                lines = [(label, value) for label, value in _amounts(slip, "deductions") if not _is_system_deduction(label)
                         and (_imported(slip) or not (label.lower().startswith(ENGINE_PREFIXES) or label.lower() in recurring_titles[e.id]))]
            for label, value in lines:
                if value:
                    items.append(((e.name, e.code, date(slip.year, slip.month, 1), label), e, [label, "--", _period(slip.year, slip.month), "--", num(value), SOURCE_PAYSLIP], value))
    items.sort(key=lambda item: item[0])
    table = numbered([[*_person(e), *cells] for _key, e, cells, _amount in items])
    columns = ["S#", *PERSON, "Title", f"{'Allowance' if allowance else 'Deduction'} Type", "Date", "Taxable", "Amount", "Source"]
    if table:
        table.append(_total_row(len(columns), {11: sum((amount for *_x, amount in items), ZERO)}))
    first, last = months[0], months[-1]
    subtitle = f"From {_period(*first)} To {_period(*last)}" if len(months) > 1 else _period(*first)
    return Result(title, columns, table, subtitle=subtitle, note=_note(source, table, f"{title.split()[0]} history (requests, recurring lines or payroll summary)"))


@report("allowancereport")
def allowance_report(ctx: Ctx) -> Result:
    """Allowances: approved Allowance requests (one-off), Employee Recurring Allowances and the allowance lines of payslips (setup allowances; "Other Allowance" of loaded salary sheets)."""
    return _adjustment_report(ctx, "Allowance Report", "allowance", "payroll-recurring-allowance", "AllowanceType", ("non_recurring_allowance", "is_recurring_allowance"), "IsTaxable",
                              "Sources: approved Allowance requests, Employee Recurring Allowances, and allowance lines of payslips (the lump 'Total Allowances' of a loaded Payroll Summary is not an allowance and is left out)")


@report("deduction")
def deduction_report(ctx: Ctx) -> Result:
    """Deductions: approved Deduction requests (one-off), Employee Recurring Deductions and the deduction lines of payslips (Car Dep, Work From Home, EOBI ...).
    Absence, loan, advance, fund and tax deductions have their own reports and are not repeated here."""
    return _adjustment_report(ctx, "Deduction Report", "deduction", "payroll-recurring-deduction", "DeductionType", ("non_recurring_deduction", "is_recurring_deduction"), "IsTaxable",
                              "Sources: approved Deduction requests, Employee Recurring Deductions, and deduction lines of payslips (absence, loan, advance, fund and tax lines have their own reports)")


# ---- advance salary and reimbursement (requests + imported payslip lines) -------------------------------------------


def _request_and_payslip_report(ctx: Ctx, title: str, screen: str, extra: list[tuple[str, str]], line_test: Any, source: str, missing: str, window: Window,
                                by_employee: bool = False) -> Result:
    """Approved requests of one screen plus the matching lines of payslips loaded from the previous system (made-by-payroll slips would repeat the requests)."""
    items: list[tuple[tuple, Employee, list[str], Decimal]] = []
    for row, v, e, day in _requests(ctx, screen, ("Date",), window):
        amount = engine.money(v.get("Amount"))
        items.append(((e.name, e.code, day or date.min, str(v.get("Title", ""))), e, [str(v.get("Title", "")), _shown(day, v.get("Date")), *[str(v.get(key) or "--") for _label, key in extra], num(amount), SOURCE_REQUEST], amount))
    for slip, e in _slips(ctx, window):
        if _imported(slip):
            for label, value in _amounts(slip, "additions" if screen == "reimbursement" else "deductions"):
                if value and line_test(label):
                    items.append(((e.name, e.code, date(slip.year, slip.month, 1), label), e, [label, _period(slip.year, slip.month), *["--" for _x in extra], num(value), SOURCE_PAYSLIP], value))
    items.sort(key=lambda item: item[0])
    columns = ["S#", *PERSON, "Title", "Date", *[label for label, _key in extra], "Amount", "Source"]
    table = numbered([[*_person(e), *cells] for _key, e, cells, _amount in items])
    headers: dict[int, str] = {}
    if by_employee:
        seen = None
        for at, (_key, e, _cells, _amount) in enumerate(items):
            if e.id != seen:
                headers[at] = f"Employee : {e.name} ({e.code})"
                seen = e.id
    if table:
        table.append(_total_row(len(columns), {len(columns) - 2: sum((amount for *_x, amount in items), ZERO)}))
    return Result(title, columns, table, headers=headers, note=_note(source, table, missing))


@report("advancesalaryreport")
def advance_salary(ctx: Ctx) -> Result:
    """Approved Advance Salary requests plus the 'Advance Salary' deduction of payslips loaded from the previous system."""
    return _request_and_payslip_report(ctx, "Advance Salary Report", "advance-salary", [], lambda label: label.lower().startswith("advance salary"),
                                       "Sources: approved Advance Salary requests and the Advance Salary deduction of loaded payslips",
                                       "Advance Salary history", _window(ctx))


@report("reimbursement")
def reimbursement_report(ctx: Ctx) -> Result:
    """Approved Reimbursement requests plus the reimbursement (Expense) line of payslips loaded from the previous system."""
    return _request_and_payslip_report(ctx, "Reimbursement Report", "reimbursement", [("Category", "Category"), ("Item", "Item"), ("Receipt No", "ReceiptNo"), ("Include in Payslip", "IncludeInPayslip")],
                                       lambda label: label.lower().startswith("reimbursement"), "Sources: approved Reimbursement requests and the Reimbursement line of loaded payslips",
                                       "Reimbursement / Expense history", _window(ctx),
                                       by_employee=ctx.on("show_grouping_employee_wise_on_by_default"))


# ---- overtime ---------------------------------------------------------------------------------------------------------

OT_KEYS = ("WeekdayHours", "HolidayHours", "GazettedHours", "SpecialHours")
OT_LABELS = ("Weekday Hrs", "Holiday Hrs", "Gazetted Hrs", "Special Hrs")
OT_EXPORT = "Overtime hours and amounts (Overtime Summary / overtime requests)"


def _ot_hours(values: dict[str, Any]) -> list[Decimal]:
    return [engine.money(values.get(key)) for key in OT_KEYS]


class _OvertimeRates:
    """Overtime pay per hour exactly as Process Payroll works it out (per-day salary of the setup / hours per day x times, or the fixed rate)."""

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.salaries = {s.employee_id: s for s in ctx.db.scalars(select(EmployeeSalary))}
        self.configs: dict[str, dict[str, Any]] = {}
        self.cycles: dict[str, int] = {}

    def gross(self, e: Employee) -> Decimal:
        salary = self.salaries.get(e.id)
        return engine.r2(engine.money(salary.monthly_gross)) if salary else ZERO

    def cycle(self, e: Employee) -> int:
        salary = self.salaries.get(e.id)
        setup = salary.payroll_setup if salary else ""
        if setup not in self.cycles:
            self.cycles[setup] = att.cycle_start_day(self.ctx.db, setup or None)
        return self.cycles[setup]

    def month_of(self, e: Employee, day: date) -> tuple[int, int]:
        """(year, month) of the pay cycle that holds `day`."""
        for year, month in ((day.year, day.month), (day.year + (day.month == 12), day.month % 12 + 1)):
            first, last = att.period_of(self.cycle(e), year, month)
            if first <= day <= last:
                return year, month
        return day.year, day.month

    def rate(self, e: Employee, year: int, month: int) -> Decimal | None:
        salary = self.salaries.get(e.id)
        if salary is None:
            return None
        config = self.configs.setdefault(salary.payroll_setup, engine.settings(self.ctx.db, salary.payroll_setup))
        first, last = att.period_of(self.cycle(e), year, month)
        gross = engine.r2(engine.money(salary.monthly_gross))
        basic = engine.r2(gross * engine.money(config.get("basicPercent") or 100) / 100)
        hourly = engine.per_day_salary(gross, basic, config, (last - first).days + 1) / (engine.money(config.get("otHours") or 8) or Decimal(8))
        details = salary.details or {}
        rate = engine.money(details.get("otFixedRate")) if details.get("wdOtRate") == "Fixed Amount" else hourly * (engine.money(details.get("otTimes") or 1) or 1)
        return engine.r2(rate)


def _ot_request_rows(ctx: Ctx, window: Window, statuses: Iterable[str] | None, kind: str = "") -> list[tuple[ListRecord, dict[str, Any], Employee, date | None]]:
    rows = _requests(ctx, "overtime-request", ("Date",), window, statuses)
    return [item for item in rows if not kind or str(item[1].get("OvertimeType") or "") == kind]


def _extra_people(ctx: Ctx) -> tuple[list[str], Any]:
    """Optional Station / Department / Sub Department columns ticked under Additional Report Fields."""
    getters = {"Station": lambda e: e.station, "Department": dept, "Sub Department": lambda e: e.sub_department}
    chosen = [name for name in getters if name in ctx.extras]
    return chosen, lambda e: [getters[name](e) for name in chosen]


def _groups(ctx: Ctx, items: list[tuple[Employee, Any]]) -> tuple[list[tuple[Employee, Any]], dict[int, str]]:
    """Orders rows by department or station and marks where each group starts (the two Grouping toggles)."""
    by_department, by_station = ctx.on("grouping_department_wise"), ctx.on("grouping_station_wise")
    headers: dict[int, str] = {}
    if not by_department and not by_station:
        return items, headers
    key = (lambda e: dept(e) or "--") if by_department else (lambda e: e.station or "--")
    label = "Department" if by_department else "Station"
    items = sorted(items, key=lambda item: (key(item[0]), item[0].name, item[0].code))
    seen = None
    for at, (e, _payload) in enumerate(items):
        if key(e) != seen:
            headers[at] = f"{label} : {key(e)}"
            seen = key(e)
    return items, headers


@report("OverTimeRequestForAllEmployeesReport")
def overtime_request_report(ctx: Ctx) -> Result:
    """Every Overtime request in the dates (any state unless Status is chosen). The status key is `request_status`: `status` is the employee-status filter of the API."""
    state = ctx.get("request_status")
    rows = [item for item in _ot_request_rows(ctx, _window(ctx), None) if not state or item[0].status == state]
    source = _note("Source: Overtime requests", rows, "Overtime requests")
    if ctx.on("show_summarize_view"):
        per: dict[int, list[Any]] = {}
        for row, v, e, day in rows:
            slot = per.setdefault(e.id, [e, 0, [ZERO] * 4])
            slot[1] += 1
            slot[2] = [a + b for a, b in zip(slot[2], _ot_hours(v))]
        ordered = sorted(per.values(), key=lambda slot: (slot[0].name, slot[0].code))
        columns = ["S#", *PERSON, "Requests", *OT_LABELS, "Total Hrs"]
        table = numbered([[*_person(e), str(count), *[_hours(h, False) for h in hours], _hours(sum(hours, ZERO), False)] for e, count, hours in ordered])
        if table:
            parts = [sum((slot[2][i] for slot in ordered), ZERO) for i in range(4)]
            table.append(_sum_row(columns, Requests=str(sum(slot[1] for slot in ordered)), **{label.replace(" ", "_"): _hours(parts[i], False) for i, label in enumerate(OT_LABELS)},
                                  Total_Hrs=_hours(sum(parts, ZERO), False)))
        return Result("Overtime Request Report", columns, table, note=source)
    rows.sort(key=lambda item: (item[2].name, item[2].code, item[3] or date.min, item[0].id))
    columns = ["S#", *PERSON, "Title", "Date", "Overtime Type", *OT_LABELS, "Total Hrs", "Status"]
    table = numbered([[*_person(e), str(v.get("Title", "")), _shown(day, v.get("Date")), str(v.get("OvertimeType") or "--"), *[_hours(h, False) for h in _ot_hours(v)],
                       _hours(sum(_ot_hours(v), ZERO), False), row.status] for row, v, e, day in rows])
    if table:
        parts = [sum((_ot_hours(v)[i] for _r, v, _e, _d in rows), ZERO) for i in range(4)]
        table.append(_sum_row(columns, **{label.replace(" ", "_"): _hours(parts[i], False) for i, label in enumerate(OT_LABELS)}, Total_Hrs=_hours(sum(parts, ZERO), False)))
    return Result("Overtime Request Report", columns, table, note=source)


@report("manualovertimereport")
def overtime_register(ctx: Ctx) -> Result:
    """Overtime Register: approved Overtime requests, one line per request. Round Off sets each line's total to the nearest whole hour."""
    clock, rounding = ctx.on("hh_mm_ss"), ctx.on("round_off_ot_hours")
    chosen, extra = _extra_people(ctx)
    items: list[tuple[Employee, tuple[list[str], list[Decimal], Decimal]]] = []
    for row, v, e, day in sorted(_ot_request_rows(ctx, _window(ctx), engine.APPROVED), key=lambda item: (item[2].name, item[2].code, item[3] or date.min, item[0].id)):
        hours = _ot_hours(v)
        total = sum(hours, ZERO)
        if rounding:
            total = total.to_integral_value(rounding=ROUND_HALF_UP)
        items.append((e, ([e.code, e.name, *extra(e), _shown(day, v.get("Date")), str(v.get("OvertimeType") or "--"), *[_hours(h, clock) for h in hours], _hours(total, clock)], hours, total)))
    ordered, headers = _groups(ctx, items)
    columns = ["S#", "Employee Code", "Employee Name", *chosen, "Date", "Overtime Type", *OT_LABELS, "Total Hrs"]
    table = numbered([payload[0] for _e, payload in ordered])
    if table:
        parts = [sum((payload[1][i] for _e, payload in ordered), ZERO) for i in range(4)]
        table.append(_sum_row(columns, **{label.replace(" ", "_"): _hours(parts[i], clock) for i, label in enumerate(OT_LABELS)}, Total_Hrs=_hours(sum((payload[2] for _e, payload in ordered), ZERO), clock)))
    return Result("Overtime Register Report", columns, table, headers=headers, note=_note("Source: approved Overtime requests", table, OT_EXPORT))


@report("OvertimeDetailReport")
def overtime_detail(ctx: Ctx) -> Result:
    """Overtime Detail: approved Overtime requests day by day, with the amount Process Payroll pays for them, and the monthly overtime hours/amount of payslips loaded from the previous system."""
    window = _window(ctx)
    rates = _OvertimeRates(ctx)
    items: list[tuple[tuple, Employee, list[str], Decimal, Decimal]] = []
    for row, v, e, day in _ot_request_rows(ctx, window, engine.APPROVED):
        hours = _ot_hours(v)
        total = sum(hours, ZERO)
        rate = rates.rate(e, *rates.month_of(e, day)) if day else None
        amount = engine.r2(total * rate) if rate is not None else None
        items.append(((e.name, e.code, day or date.min, row.id), e, [_shown(day, v.get("Date")), str(v.get("OvertimeType") or "--"), *[_hours(h, False) for h in hours], _hours(total, False),
                                                                    num(amount) if amount is not None else "--", SOURCE_REQUEST], total, amount or ZERO))
    for slip, e in _slips(ctx, window):
        if _imported(slip):
            hours, amount = _overtime(slip)
            if hours or amount:
                items.append(((e.name, e.code, date(slip.year, slip.month, 1), 0), e, [_period(slip.year, slip.month), "Monthly total", "--", "--", "--", "--", _hours(hours, False), num(amount), SOURCE_PAYSLIP], hours, amount))
    items.sort(key=lambda item: item[0])
    columns = ["S#", *PERSON, "Date", "Overtime Type", *OT_LABELS, "Total Hrs", "Amount", "Source"]
    table = numbered([[*_person(e), *cells] for _k, e, cells, _h, _a in items])
    if table:
        table.append(_sum_row(columns, Total_Hrs=_hours(sum((h for _k, _e, _c, h, _a in items), ZERO), False), Amount=num(sum((a for *_x, a in items), ZERO))))
    return Result("Overtime Detail Report", columns, table, note=_note("Sources: approved Overtime requests (amount worked out as Process Payroll does) and overtime of loaded payslips", table, OT_EXPORT))


@report("overtimereport")
def overtime_summary(ctx: Ctx) -> Result:
    """Overtime Summary per employee and pay month: hours (approved requests of the pay cycle, else the hours of the loaded salary sheet), the hourly rate and the amount
    (what the payslip paid, else hours x the payroll rate)."""
    rates = _OvertimeRates(ctx)
    kind = ctx.get("overtime_type")
    clock, breakup = ctx.on("hh_mm_ss"), ctx.on("ot_breakup")
    chosen = [name for name in ("Station", "Department") if name in ctx.extras]
    signature = "Signature" in ctx.extras
    months = ctx.months()
    scoped = {e.id: e for e in _scoped(ctx)}
    requests = _ot_request_rows(ctx, NO_WINDOW, engine.APPROVED, kind)
    per: dict[tuple[int, int, int], dict[str, Any]] = {}
    for year, month in months:
        for row, v, e, day in requests:
            first, last = att.period_of(rates.cycle(e), year, month)
            if day and first <= day <= last:
                slot = per.setdefault((e.id, year, month), {"e": e, "hours": [ZERO] * 4, "slip": (ZERO, ZERO)})
                slot["hours"] = [a + b for a, b in zip(slot["hours"], _ot_hours(v))]
    if not kind:
        for slip, e in _slips(ctx, months=set(months)):
            hours, amount = _overtime(slip)
            if e.id in scoped and (hours or amount):
                per.setdefault((e.id, slip.year, slip.month), {"e": e, "hours": [ZERO] * 4, "slip": (ZERO, ZERO)})["slip"] = (hours, amount)
    rows = []
    for (_employee_id, year, month), slot in per.items():
        e, parts = slot["e"], slot["hours"]
        slip_hours, slip_amount = slot["slip"]
        total = sum(parts, ZERO) or slip_hours
        rate = rates.rate(e, year, month)
        rows.append({"e": e, "year": year, "month": month, "gross": rates.gross(e), "rate": rate, "parts": parts, "total": total,
                     "amount": slip_amount or (engine.r2(total * rate) if rate is not None else ZERO)})
    keys = {"Employee Code": lambda r: (r["e"].code, r["year"], r["month"]), "Department": lambda r: (dept(r["e"]), r["e"].name, r["year"], r["month"]),
            "Station": lambda r: (r["e"].station, r["e"].name, r["year"], r["month"])}
    rows.sort(key=keys.get(ctx.get("order_by"), lambda r: (r["e"].name, r["e"].code, r["year"], r["month"])), reverse=ctx.get("sequence").startswith("Descending"))
    ordered, headers = _groups(ctx, [(r["e"], r) for r in rows])
    columns = ["S#", "Employee Code", "Employee Name", *chosen, "Salary Period", "Gross Salary", "OT Rate / Hour", *(OT_LABELS if breakup else []), "OT Hours", "OT Amount", *(["Signature"] if signature else [])]
    place = {"Station": lambda e: e.station, "Department": dept}
    table = numbered([[r["e"].code, r["e"].name, *[place[name](r["e"]) for name in chosen], _period(r["year"], r["month"]), num(r["gross"]), num(r["rate"]) if r["rate"] is not None else "--",
                       *([_hours(h, clock) for h in r["parts"]] if breakup else []), _hours(r["total"], clock), num(r["amount"]), *([""] if signature else [])] for _e, r in ordered])
    if table:
        parts = [sum((r["parts"][i] for _e, r in ordered), ZERO) for i in range(4)]
        table.append(_sum_row(columns, **({label.replace(" ", "_"): _hours(parts[i], clock) for i, label in enumerate(OT_LABELS)} if breakup else {}),
                              OT_Hours=_hours(sum((r["total"] for _e, r in ordered), ZERO), clock), OT_Amount=num(sum((r["amount"] for _e, r in ordered), ZERO))))
    return Result("Overtime Summary", columns, table, headers=headers,
                  note=_note("Sources: approved Overtime requests per pay cycle and overtime of payslips (rate and amount as Process Payroll works them out)", table, OT_EXPORT))


# ---- loans ------------------------------------------------------------------------------------------------------------


@dataclass
class Loan:
    employee: Employee
    source: str
    loan_type: str
    title: str
    taken: date | None
    taken_text: str
    amount: Decimal | None
    monthly: Decimal
    start_text: str
    paid: list[tuple[int, int, Decimal, Decimal]] = field(default_factory=list)  # (year, month, instalment, balance after)
    balance: Decimal = ZERO
    as_of: str = "--"
    timeline: list[tuple[int, int, Decimal, Decimal, Decimal]] = field(default_factory=list)  # (year, month, issued, recovered, balance)
    description: str = "--"
    starts: date | None = None  # the repayment start date; None for a loan loaded from payslips, which only has the month
    ends: date | None = None  # the last instalment: the start date plus (instalments - 1) months

    @property
    def recovered(self) -> Decimal:
        return sum((p[2] for p in self.paid), ZERO)

    @property
    def cleared(self) -> bool:
        return self.balance <= 0


def _last_instalment(start: date | None, total: Decimal, monthly: Decimal) -> date | None:
    """The Loan End Date: the repayment start date plus one month for every instalment after the first (50,000 at 12,500 from 26 May ends on 26 Aug)."""
    if not start or monthly <= 0 or total <= 0:
        return None
    months = math.ceil(total / monthly) - 1
    index = start.year * 12 + start.month - 1 + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(start.day, calendar.monthrange(year, month + 1)[1]))


def _is_loan_line(label: str) -> bool:
    lowered = label.lower().strip()
    return lowered == "loan" or lowered.startswith(("loan:", "loans"))


def _derived_loans(ctx: Ctx) -> list[Loan]:
    """Loans of payslips loaded from the previous system: its Payroll Summary gives each month's Requested Loan, Loan Installment and Loan Balance.
    A month with a Requested Loan starts a loan; the months after belong to it until the next one starts."""
    entries: dict[int, list[tuple[int, int, Decimal, Decimal, Decimal, Decimal]]] = defaultdict(list)
    people: dict[int, Employee] = {}
    for slip, e in _slips(ctx):
        carried = "legacy_loan" in (slip.lines or {})  # made by Process Payroll while a loan of the previous system was still running (its line is exactly "Loan")
        if not (_imported(slip) or carried):
            continue
        figures = engine.legacy_loan_figures(slip) or {}
        deducted = sum((value for label, value in _amounts(slip, "deductions") if (label.strip().lower() == "loan" if carried else _is_loan_line(label))), ZERO)
        requested, installment, balance = (engine.money(figures.get(key)) for key in ("requested", "installment", "balance"))
        if requested or installment or balance or deducted:
            entries[e.id].append((slip.year, slip.month, requested, installment, balance, deducted))
            people[e.id] = e
    out = []
    for employee_id, items in entries.items():
        runs: list[list[tuple[int, int, Decimal, Decimal, Decimal, Decimal]]] = []
        for item in sorted(items):
            if item[2] > 0 or not runs:
                runs.append([item])
            else:
                runs[-1].append(item)
        for run in runs:
            first, last = run[0], run[-1]
            started = first[2] > 0
            loan = Loan(people[employee_id], SOURCE_PAYSLIP, "--", "--", date(first[0], first[1], 1) if started else None, _period(first[0], first[1]) if started else "--",
                        first[2] if started else None, last[3], "--", balance=last[4], as_of=_period(last[0], last[1]))
            loan.paid = [(y, m, deducted, balance) for y, m, _r, _i, balance, deducted in run if deducted > 0]
            loan.timeline = [(y, m, requested, deducted, balance) for y, m, requested, _i, balance, deducted in run]
            out.append(loan)
    return out


def _request_loans(ctx: Ctx) -> list[Loan]:
    """Approved Loan requests, with the instalments Process Payroll took (`loans` of the payslips) and the Loan Adjustment requests."""
    wanted = _requests(ctx, "loan-request", ("LoanDate",), NO_WINDOW)
    if not wanted:
        return []
    slips: dict[int, list[Payslip]] = defaultdict(list)
    for slip, e in _slips(ctx):
        slips[e.id].append(slip)
    out = []
    for row, v, e, day in wanted:
        total, monthly = engine._adjusted_loan(v, engine.approved_requests(ctx.db, "loan-adjustment", e.id), 9999, 12)
        starts = leave_service.parse_day(str(v.get("RepaymentStartDate") or ""))
        loan = Loan(e, SOURCE_REQUEST, str(v.get("LoanType") or "--"), str(v.get("Title") or "--"), day, _shown(day, v.get("LoanDate")), total, monthly,
                    _shown(starts, v.get("RepaymentStartDate")), description=str(v.get("Description") or "--"), starts=starts, ends=_last_instalment(starts, total, monthly))
        running = total
        by_month: dict[tuple[int, int], Decimal] = {}
        for slip in slips[e.id]:
            amount = engine.money(((slip.lines or {}).get("loans") or {}).get(str(row.id)))
            if amount:
                by_month[(slip.year, slip.month)] = by_month.get((slip.year, slip.month), ZERO) + amount
        for (year, month), amount in sorted(by_month.items()):
            running -= amount
            loan.paid.append((year, month, amount, max(ZERO, running)))
        loan.balance = max(ZERO, total - loan.recovered)
        issued = (day.year, day.month) if day else None
        keys = sorted(set(by_month) | ({issued} if issued else set()))
        balance = total
        for year, month in keys:
            balance -= by_month.get((year, month), ZERO)
            loan.timeline.append((year, month, total if (year, month) == issued else ZERO, by_month.get((year, month), ZERO), max(ZERO, balance)))
        last = loan.paid[-1] if loan.paid else None
        loan.as_of = _period(last[0], last[1]) if last else (_period(day.year, day.month) if day else "--")
        out.append(loan)
    return out


def _loans(ctx: Ctx) -> list[Loan]:
    """All loans of the filtered employees after the General Loan Type and the pending/cleared toggles."""
    kind = ctx.get("general_loan_type")
    pending, cleared = _either(ctx, "employees_with_pending_dues", "employees_with_cleared_dues")
    loans = _request_loans(ctx) + ([] if kind else _derived_loans(ctx))
    loans = [loan for loan in loans if (not kind or loan.loan_type == kind) and (cleared if loan.cleared else pending)]
    return sorted(loans, key=lambda loan: (loan.employee.name, loan.employee.code, loan.taken or date.min, loan.as_of))


LOAN_EXPORT = "Loan history (loans, instalments and balances)"
LOAN_SOURCE = "Sources: approved Loan requests (instalments from payslips) and the Requested Loan / Loan Installment / Loan Balance of payslips loaded from the previous system, where a loan runs from the month it is requested until the next request"


def _whole(value: Decimal) -> str:
    return f"{value.quantize(Decimal(1), rounding=ROUND_HALF_UP):,}"


def _short(day: date | None, raw: str = "--") -> str:
    return day.strftime("%d-%b-%y") if day else (raw or "--")


LOAN_COLUMNS = ["S#", "Code", "Name", "Station", "Department", "Group", "Designation", "Title", "General Loan Type", "Loan Date", "Description", "Loan Amount", "Repayment Start Date",
                "Monthly Repayment Amount (Employee)", "Loan End Date", "Monthly Repayment Amount (Employer)", "Amount Repaid (Employee)", "Amount Repaid (Employer)", "Amount Pending", "Status"]
# The workbook FlowHCM downloads has its own order and names (it is not the screen): who, then the loan, then the money.
LOAN_SHEET = ["S#", "EmployeeCode", "EmployeeName", "Station", "Description", "Department", "Group", "Designation", "VendorName", "Title", "General Loan Type", "Loan Date",
              "Repayment Start Date", "Loan Amount", "Repayment Amount (Employee)", "Loan End Date", "Repayment Amount (Employer)", "Amount Repaid (Employee)", "Amount Repaid (Employer)",
              "Amount Pending", "Status"]
LOAN_SHEET_WIDTHS = [6, 14, 28, 11, 18, 30, 24, 34, 14, 18, 18, 12, 20, 14, 26, 14, 26, 24, 24, 16, 12]
LOAN_SHEET_MONEY = {"Loan Amount", "Repayment Amount (Employee)", "Repayment Amount (Employer)", "Amount Repaid (Employee)", "Amount Repaid (Employer)", "Amount Pending"}


@report("loanreport")
def loan_balance(ctx: Ctx) -> Result:
    """Loan Balance Report in FlowHCM's layout: one line per loan (title, type, dates, the amount, the repayment amounts, repaid, pending, Pending / Completed) and a Grand Total.
    The Excel download is the workbook layout of FlowHCM (`export`), a different column order from the screen and the PDF."""
    loans = _loans(ctx)
    table, sheet = [], []
    for at, l in enumerate(loans, start=1):
        who = l.employee
        pending = "Completed" if l.cleared else "Pending"
        amount = l.amount if l.amount is not None else None
        end = _short(l.ends)
        loan_date = l.taken_text if l.source == SOURCE_PAYSLIP else _short(l.taken, l.taken_text)  # a loan loaded from payslips only knows its month
        start = _short(l.starts, l.start_text)
        table.append([str(at), who.code, who.name, who.station, dept(who), who.employee_group, who.designation, l.title, l.loan_type, loan_date, l.description,
                      _whole(amount) if amount is not None else "--", start, _whole(l.monthly), end, "0", _whole(l.recovered), "0", _whole(l.balance), pending])
        values = {"S#": at, "EmployeeCode": who.code, "EmployeeName": who.name, "Station": who.station, "Description": l.description, "Department": dept(who), "Group": who.employee_group,
                  "Designation": who.designation, "VendorName": who.vendor or "--", "Title": l.title, "General Loan Type": l.loan_type, "Loan Date": loan_date,
                  "Repayment Start Date": start, "Loan Amount": int(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP)) if amount is not None else None,
                  "Repayment Amount (Employee)": int(l.monthly.quantize(Decimal(1), rounding=ROUND_HALF_UP)), "Loan End Date": end, "Repayment Amount (Employer)": 0,
                  "Amount Repaid (Employee)": int(l.recovered.quantize(Decimal(1), rounding=ROUND_HALF_UP)), "Amount Repaid (Employer)": 0,
                  "Amount Pending": int(l.balance.quantize(Decimal(1), rounding=ROUND_HALF_UP)), "Status": pending}
        sheet.append([values[name] for name in LOAN_SHEET])
    export = None
    if table:
        sums = {"Loan Amount": sum((l.amount or ZERO for l in loans), ZERO), "Monthly Repayment Amount (Employee)": sum((l.monthly for l in loans), ZERO),
                "Monthly Repayment Amount (Employer)": ZERO, "Amount Repaid (Employee)": sum((l.recovered for l in loans), ZERO), "Amount Repaid (Employer)": ZERO,
                "Amount Pending": sum((l.balance for l in loans), ZERO)}
        total = [""] * len(LOAN_COLUMNS)
        total[0] = "Grand Total"
        for name, value in sums.items():
            total[LOAN_COLUMNS.index(name)] = _whole(value)
        table.append(total)
        # the workbook names the repayment amounts without "Monthly"
        sheet_sums = {"Loan Amount": sums["Loan Amount"], "Repayment Amount (Employee)": sums["Monthly Repayment Amount (Employee)"], "Repayment Amount (Employer)": ZERO,
                      "Amount Repaid (Employee)": sums["Amount Repaid (Employee)"], "Amount Repaid (Employer)": ZERO, "Amount Pending": sums["Amount Pending"]}
        export = {"columns": LOAN_SHEET, "rows": sheet, "widths": LOAN_SHEET_WIDTHS, "money": sorted(LOAN_SHEET_MONEY),
                  "total": [("Grand Total" if name == "S#" else int(sheet_sums[name].quantize(Decimal(1), rounding=ROUND_HALF_UP)) if name in sheet_sums else None) for name in LOAN_SHEET]}
    return Result("Loan Balance Report", LOAN_COLUMNS, table, note=_note(LOAN_SOURCE, table, LOAN_EXPORT), export=export)

LEDGER_COLUMNS = ["S#", "Code", "Name", "Station", "Department", "Group", "Designation", "Title", "General Loan Type", "Loan Date", "Description", "Loan Amount", "Repayment Start Date",
                  "Monthly Repayment Amount (Employee)", "Month", "Loan Issued", "Instalment Recovered", "Balance"]


@report("LoanLedgerReport")
def loan_ledger(ctx: Ctx) -> Result:
    """Loan Ledger in the layout of the Loan Balance Report (who, the loan, its amount and repayment) with the month: one line per loan and month of the range, the loan issued, the
    instalment recovered and the balance the payslip shows."""
    months = set(ctx.months())
    rows: list[list[str]] = []
    issued_total = recovered_total = ZERO
    for l in _loans(ctx):
        who = l.employee
        loan_date = l.taken_text if l.source == SOURCE_PAYSLIP else _short(l.taken, l.taken_text)
        for year, month, issued, recovered, balance in l.timeline:
            if (year, month) not in months:
                continue
            rows.append([who.code, who.name, who.station, dept(who), who.employee_group, who.designation, l.title, l.loan_type, loan_date, l.description,
                         _whole(l.amount) if l.amount is not None else "--", _short(l.starts, l.start_text), _whole(l.monthly), _period(year, month), _whole(issued), _whole(recovered), _whole(balance)])
            issued_total += issued
            recovered_total += recovered
    table = numbered(rows)
    if table:
        total = [""] * len(LEDGER_COLUMNS)
        total[0], total[LEDGER_COLUMNS.index("Loan Issued")], total[LEDGER_COLUMNS.index("Instalment Recovered")] = "Grand Total", _whole(issued_total), _whole(recovered_total)
        table.append(total)
    return Result("Loan Ledger Report", LEDGER_COLUMNS, table, note=_note(LOAN_SOURCE, table, LOAN_EXPORT))


def _schedule(loan: Loan) -> list[list[str]]:
    """Instalments already taken (from payslips), then the ones still to come at the monthly repayment until the balance is gone."""
    rows = [[str(n), _period(y, m), num(amount), "Paid", num(balance)] for n, (y, m, amount, balance) in enumerate(loan.paid, start=1)]
    left = loan.balance
    if left > 0 and loan.monthly > 0:
        year, month = (loan.paid[-1][0], loan.paid[-1][1]) if loan.paid else ((loan.taken.year, loan.taken.month) if loan.taken else (date.today().year, date.today().month))
        number = len(loan.paid)
        for _ in range(min(120, math.ceil(left / loan.monthly))):
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
            number += 1
            step = min(loan.monthly, left)
            left -= step
            rows.append([str(number), _period(year, month), num(step), "Scheduled", num(left)])
    return rows


@report("loanSchedule")
def loan_report(ctx: Ctx) -> Result:
    """Loan Report: loans with a Loan Date in the dates; with Show Schedule each loan's instalments (paid and still to come) under a heading."""
    window = _window(ctx)
    loans = [l for l in _loans(ctx) if _inside(l.taken, window) or (l.taken is None and window == NO_WINDOW)]
    if ctx.on("show_schedule"):
        rows: list[list[str]] = []
        headers: dict[int, str] = {}
        for l in loans:
            headers[len(rows)] = (f"{l.employee.name} ({l.employee.code}) | Loan : {l.title} | Type : {l.loan_type} | Loan Date : {l.taken_text} | Loan Amount : "
                                  f"{num(l.amount) if l.amount is not None else '--'} | Monthly Repayment : {num(l.monthly)} | Balance : {num(l.balance)} as of {l.as_of}")
            rows.extend(_schedule(l))
        # S# is the instalment number within its loan; each loan starts under its own heading.
        return Result("Loan Report", ["S#", "Month", "Amount", "Status", "Balance After"], rows, headers=headers, note=_note(LOAN_SOURCE, rows, LOAN_EXPORT))
    columns = ["S#", "Employee Code", "Employee Name", "Loan Type", "Title", "Loan Date", "Loan Amount", "Monthly Repayment", "Repayment Start", "Instalments Paid", "Recovered", "Balance", "Status", "Source"]
    table = numbered([[l.employee.code, l.employee.name, l.loan_type, l.title, l.taken_text, num(l.amount) if l.amount is not None else "--", num(l.monthly), l.start_text, str(len(l.paid)),
                       num(l.recovered), num(l.balance), "Cleared" if l.cleared else "Pending", l.source] for l in loans])
    if table:
        table.append(_total_row(len(columns), {6: sum((l.amount or ZERO for l in loans), ZERO), 10: sum((l.recovered for l in loans), ZERO), 11: sum((l.balance for l in loans), ZERO)}))
    return Result("Loan Report", columns, table, note=_note(LOAN_SOURCE, table, LOAN_EXPORT))


# ---- provident fund and voluntary pension -----------------------------------------------------------------------------

FUND_EXPORT = "PF ledger (Employee PF and Organization PF contributions, opening PF, withdrawals)"


def _is_vps(label: str) -> bool:
    lowered = label.lower()
    return "voluntary pension" in lowered or "vps" in lowered.split() or lowered.endswith(" vps")


def _is_pf(label: str) -> bool:
    lowered = label.lower()
    return not _is_vps(label) and "loan" not in lowered and ("provident fund" in lowered or lowered.startswith(("employee pf", "pf ")))


@dataclass
class Fund:
    employee: Employee
    moves: dict[tuple[int, int], list[Decimal]] = field(default_factory=lambda: defaultdict(lambda: [ZERO] * 5))  # employee share, employer share, profit, withdrawal, PF loan

    def total(self, upto: tuple[int, int] | None = None) -> list[Decimal]:
        sums = [ZERO] * 5
        for key, parts in self.moves.items():
            if upto is None or key < upto:
                sums = [a + b for a, b in zip(sums, parts)]
        return sums


def _fund_moves(ctx: Ctx, vps: bool) -> dict[int, Fund]:
    """Contributions per employee and month: payslip lines (approved payslips), Opening PF, approved Profit Fund and PF Withdrawal requests (provident fund only)."""
    test = _is_vps if vps else _is_pf
    funds: dict[int, Fund] = {}

    def of(e: Employee) -> Fund:
        return funds.setdefault(e.id, Fund(e))

    for slip, e in _slips(ctx, approved_only=True):
        for label, value in _amounts(slip, "deductions"):
            if value and test(label):
                of(e).moves[(slip.year, slip.month)][0] += value
            elif value and not vps and "pf loan" in label.lower():
                of(e).moves[(slip.year, slip.month)][4] += value
        for label, value in _amounts(slip, "employer"):
            if value and test(label):
                of(e).moves[(slip.year, slip.month)][1] += value
    if not vps:
        names = list(calendar.month_name)
        for cells, e in _listed(ctx, "payroll-opening-pf"):
            cells = [*cells, *[""] * 5]
            try:
                key = (int(engine.money(cells[1])), names.index(str(cells[2])))
            except ValueError:
                key = (0, 0)
            of(e).moves[key][0] += engine.money(cells[3])
            of(e).moves[key][1] += engine.money(cells[4])
        for row, v, e, day in _requests(ctx, "profit-fund", ("Date",)):
            try:
                key = (int(engine.money(v.get("Year"))), list(calendar.month_name).index(str(v.get("Month"))))
            except ValueError:
                key = (day.year, day.month) if day else (0, 0)
            of(e).moves[key][2] += engine.money(v.get("Amount"))
        for row, v, e, day in _requests(ctx, "pf-withdrawal", ("Date",)):
            of(e).moves[(day.year, day.month) if day else (0, 0)][3] += engine.money(v.get("Amount"))
    return funds


@report("providentfundsreport")
def provident_fund(ctx: Ctx) -> Result:
    """Provident Fund balance per employee: Opening PF + employee and organization shares of approved payslips + profit - withdrawals (PF loan deductions shown on request)."""
    funds = sorted(_fund_moves(ctx, False).values(), key=lambda f: (f.employee.name, f.employee.code))
    loans = ctx.on("show_pf_loan_details")
    columns = ["S#", "Code", "Name", "Station", "Department", "Group", "Designation", "Employee's Share", "Organization's Share", "Profit", "Withdrawals", "Balance", *(["PF Loan Deducted"] if loans else [])]
    rows = []
    sums = [ZERO] * 6
    for f in funds:
        emp, org, profit, out, loan = f.total()
        balance = emp + org + profit - out
        rows.append([*_person(f.employee), num(emp), num(org), num(profit), num(out), num(balance), *([num(loan)] if loans else [])])
        sums = [a + b for a, b in zip(sums, (emp, org, profit, out, balance, loan))]
    table = numbered(rows)
    if table:
        table.append(_total_row(len(columns), {7: sums[0], 8: sums[1], 9: sums[2], 10: sums[3], 11: sums[4], **({12: sums[5]} if loans else {})}))
    return Result("Provident Fund Report", columns, table, note=_note("Sources: Provident Fund lines of approved payslips, Opening PF, Profit Fund and PF Withdrawal requests", table, FUND_EXPORT))


@report("pfledger")
def pf_ledger(ctx: Ctx) -> Result:
    """PF Ledger: per employee, each month of the range with contributions, profit, withdrawal and the running balance (opening balance = everything before the range)."""
    months = ctx.months()
    first = months[0]
    loans = ctx.on("pf_loan_history")
    columns = ["S#", "Month", "Employee's Share", "Organization's Share", "Profit", "Withdrawal", *(["PF Loan"] if loans else []), "Balance"]
    rows: list[list[str]] = []
    headers: dict[int, str] = {}
    for f in sorted(_fund_moves(ctx, False).values(), key=lambda fund: (fund.employee.name, fund.employee.code)):
        emp, org, profit, out, _loan = f.total(first)
        balance = emp + org + profit - out
        lines = []
        if balance:
            lines.append(["Opening Balance", "", "", "", "", *([""] if loans else []), num(balance)])
        for key in months:
            if key not in f.moves:
                continue
            e_share, o_share, gain, taken, loan = f.moves[key]
            balance += e_share + o_share + gain - taken
            lines.append([_period(*key), num(e_share), num(o_share), num(gain), num(taken), *([num(loan)] if loans else []), num(balance)])
        if lines:
            e = f.employee
            headers[len(rows)] = f"Name : {e.name} ({e.code}) | Station : {e.station or '--'} | Department : {dept(e) or '--'} | Designation : {e.designation or '--'}"
            rows.extend(lines)
    return Result("PF Ledger Report", columns, numbered(rows), headers=headers, subtitle=f"{_period(*first)} - {_period(*months[-1])}" if len(months) > 1 else _period(*first),
                  note=_note("Sources: Provident Fund lines of approved payslips, Opening PF, Profit Fund and PF Withdrawal requests", rows, FUND_EXPORT))


@report("VoluntaryPensionSchemeReport")
def voluntary_pension(ctx: Ctx) -> Result:
    """Voluntary Pension Scheme: per employee the employee and employer VPS contributions of all approved payslips."""
    funds = sorted(_fund_moves(ctx, True).values(), key=lambda f: (f.employee.name, f.employee.code))
    columns = ["S#", "Code", "Name", "Station", "Department", "Group", "Designation", "Months", "Employee's VPS", "Employer's VPS", "Total"]
    rows = []
    sums = [ZERO] * 3
    for f in funds:
        emp, org = f.total()[:2]
        rows.append([*_person(f.employee), str(sum(1 for parts in f.moves.values() if parts[0] or parts[1])), num(emp), num(org), num(emp + org)])
        sums = [a + b for a, b in zip(sums, (emp, org, emp + org))]
    table = numbered(rows)
    if table:
        table.append(_total_row(len(columns), {8: sums[0], 9: sums[1], 10: sums[2]}))
    return Result("Voluntary Pension Scheme Report", columns, table, note=_note("Source: Voluntary Pension lines of approved payslips", table, "VPS contributions"))


# ---- salary distribution ----------------------------------------------------------------------------------------------


@report("salaryDistributionReport")
def salary_distribution(ctx: Ctx) -> Result:
    """Each employee's net salary of the month split by their Salary Distribution lines (station : percent), as Process Salary Distribution does."""
    kind = ctx.get("payslip_type")
    months = set(ctx.months())
    lines: dict[int, list[str]] = {}
    for cells, e in _listed(ctx, "payroll-salary-distribution"):
        if len(cells) > 1 and isinstance(cells[1], list):
            lines.setdefault(e.id, [str(item) for item in cells[1]])
    rows = []
    without = 0
    total = ZERO
    for slip, e in _slips(ctx, months=months):
        if kind in ("Salary", "FnF") and slip.payslip_type != kind:
            continue
        if e.id not in lines:
            without += 1
            continue
        for line in lines[e.id]:
            station, _, percent = line.partition(":")
            amount = engine.r2(slip.net * engine.money(percent) / 100)
            total += amount
            rows.append([e.code, e.name, _period(slip.year, slip.month), station.strip(), f"{engine.money(percent).normalize():f}%", num(amount)])
    table = numbered(rows)
    if table:
        table.append(["", "Total", "", "", "", "", num(total)])
    note = _note("Source: Salary Distribution lines (Payroll > Salary Distribution) and the net salary of the payslips", table, "Salary Distribution lines per employee")
    if without and table:
        note += f" {without} payslip(s) were left out because the employee has no Salary Distribution."
    return Result("Salary Distribution Report", ["S#", "Employee Code", "Employee Name", "Salary Period", "Station", "Percentage", "Amount"], table, note=note)

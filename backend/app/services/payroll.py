"""Payroll calculation for one month (Process Payroll).

Inputs per employee:
- Salary Setup (``employee_salaries``): payroll setup, monthly gross, overtime rates.
- The payroll setup's settings (``payroll-setup:<name>``): basic %, allowance/deduction lines, annual tax slabs,
  per-day salary method, overtime hours per day, auto deduction for absence.
- Per-employee lists: recurring allowances/deductions (``payroll-recurring-allowance`` / ``-deduction``) and funds
  (``payroll-fund``: provident fund / VPS shares).
- Requests approved for the month: allowance, bonus, commission, reimbursement, overtime, leave encashment, deduction,
  advance salary, loans (instalments from the repayment start date until repaid), tax adjustments, hold salary.
- Attendance Close figures (absent, unpaid leave, penalty days) when "Apply Auto Deduction for Absence" is Yes.

Tax: the annual slab tax of (12 x monthly gross + this month's taxable extras), divided by 12, less tax credits approved
for the month (never below zero). Amounts are rounded to 2 decimals.
"""

from __future__ import annotations

import calendar
import json
import re
from dataclasses import dataclass, field
from datetime import date
from types import SimpleNamespace
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import Employee, EmployeeSalary, ListRecord, Payslip, SettingValue
from app.services import attendance as att
from app.services import leave as leave_service

SETUP_SCREEN = "payroll-setup:"
CHAINS = "approval-chains"
APPROVED = {"Approved", "Forcefully Approved"}
CODE = re.compile(r"\(([^()]+)\)\s*$")
ZERO = Decimal(0)


def money(value: Any) -> Decimal:
    try:
        return Decimal(str(value or 0).replace(",", "").strip() or 0)
    except ArithmeticError:
        return ZERO


def r2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def settings(db: Session, setup: str) -> dict[str, Any]:
    """The payroll setup's saved values; JSON grids (allowances, deductions, taxSlabs, ...) are decoded."""
    values: dict[str, Any] = {row.field: row.value for row in db.scalars(select(SettingValue).where(SettingValue.screen == SETUP_SCREEN + setup))}
    for key, raw in list(values.items()):
        if isinstance(raw, str) and raw[:1] in "[{":
            try:
                values[key] = json.loads(raw)
            except ValueError:
                pass
    return values


LOCK_DAY = 8  # HR can unsave or change a month's payroll until the 8th of the following month (Payroll Setup > Payroll Option > Payroll Lock Day)


def lock_date(db: Session, setup: str, year: int, month: int) -> date:
    """The last day HR may unsave, change or delete the payroll of this month: the lock day of the month after its pay cycle ends.

    October 2026 on a 26th-to-25th cycle ends on 25 Oct, so it stays open until 8 Nov; from 9 Nov it is closed and only somebody holding
    `approve:payrollunlock` (the system administrator, who can give it) may touch it."""
    _, last = att.period_of(att.cycle_start_day(db, setup), year, month)
    after_year, after_month = (last.year + 1, 1) if last.month == 12 else (last.year, last.month + 1)
    day = int(money(settings(db, setup).get("payrollLockDay")) or LOCK_DAY)
    return date(after_year, after_month, min(max(day, 1), calendar.monthrange(after_year, after_month)[1]))


def closed_setups(db: Session, setups: Iterable[str], year: int, month: int, today: date | None = None) -> list[tuple[str, date]]:
    """(payroll setup, lock date) of every setup whose payroll for this month is already closed."""
    today = today or date.today()
    found = []
    for setup in sorted(set(setups)):
        locked_on = lock_date(db, setup, year, month)
        if today > locked_on:
            found.append((setup, locked_on))
    return found


def closed_message(closed: list[tuple[str, date]], year: int, month: int) -> str:
    names = ", ".join(f"{setup or 'no payroll setup'} (closed on {locked_on:%d-%b-%Y})" for setup, locked_on in closed)
    return f"The payroll of {calendar.month_name[month]} {year} is closed: {names}. Only a system administrator, or somebody the administrator gave the Payroll Unlock permission, can change it."


def request_month(values: dict[str, Any]) -> tuple[int, int] | None:
    """The (year, month) a Year/Month request (tax adjustment) or a dated request belongs to."""
    if values.get("Year") and values.get("Month"):
        months = [name.lower() for name in calendar.month_name]
        named = str(values["Month"]).strip().lower()
        number = months.index(named) if named in months else int(money(named))
        return (int(money(values["Year"])), number) if 1 <= number <= 12 else None
    day = leave_service.parse_day(str(values.get("Date") or values.get("RequestDate") or ""))
    return (day.year, day.month) if day else None


def payslip_month_of(db: Session, setup: str, day: date) -> tuple[int, int]:
    """The (year, month) of the payslip whose pay cycle holds this day. A payslip is named after the month its cycle ends in: with a cycle from the 26th, 27 Sep is in the
    26 Sep - 25 Oct cycle, so it belongs to the October payslip (the same way Run Payroll picks a month's requests by the cycle's dates)."""
    kept = _cache(db)
    if ("cycle-start", setup) not in kept:
        kept[("cycle-start", setup)] = att.cycle_start_day(db, setup)
    start = kept[("cycle-start", setup)]
    if start > 1 and day.day >= start:
        return (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return day.year, day.month


def request_payslip_month(db: Session, data: dict[str, Any]) -> tuple[int, int] | None:
    """The payslip month a request is paid in: its own Year / Month when it has them (tax adjustment, profit fund), otherwise the payslip whose pay cycle holds its Date,
    under the payroll setup the employee is paid by. Dates before the cycle's start day stay in their calendar month, so nothing changes for a cycle that starts on the 1st."""
    values = data.get("values") or {}
    named = request_month(values)
    if named is None or (values.get("Year") and values.get("Month")):
        return named
    day = leave_service.parse_day(str(values.get("Date") or values.get("RequestDate") or ""))
    raw = data.get("employeeId")
    if day is None or not str(raw or "").isdigit():
        return named
    return payslip_month_of(db, _setup_of(db, int(raw)), day)


# Requests whose amounts feed a monthly Salary payslip. Once that payslip is Saved (Process Payroll), they cannot be filed or changed until Unsave.
PAYSLIP_REQUESTS = {
    "tax-adjustment", "deduction", "allowance", "bonus", "commission", "reimbursement", "advance-salary",
    "overtime-request", "leave-encashment", "hold-salary", "profit-fund", "loan-request", "loan-adjustment",
    "pf-withdrawal", "gratuity-withdrawal",
}  # "salary-changes" is not here: its Effective Date takes effect even in a saved month (the not disbursed payslips are taken back, see release_saved_payslips)
# A saved payslip (Pending after Save, or Approved / Forcefully Approved). Rejected ones do not block.
SAVED_PAYSLIP = {"Pending", "Approved", "Forcefully Approved"}


def approved_payslip_request_message(db: Session, screen: str, data: dict[str, Any]) -> str | None:
    """When the employee's Salary payslip for the request's month is already Saved on Process Payroll, Tax Adjustment / Deduction / similar cannot be filed or changed.
    Unlock does not bypass this: Unsave the payslip first (or Reverse if it was only Approved)."""
    if screen not in PAYSLIP_REQUESTS:
        return None
    period = request_payslip_month(db, data)
    raw = data.get("employeeId")
    if period is None or not str(raw or "").isdigit():
        return None
    year, month = period
    slip = db.scalar(select(Payslip).where(
        Payslip.employee_id == int(raw), Payslip.year == year, Payslip.month == month,
        Payslip.payslip_type == "Salary", Payslip.status.in_(SAVED_PAYSLIP),
    ))
    if slip is None:
        return None
    return (
        f"Payroll for {calendar.month_name[month]} {year} is already saved for this employee. "
        "Unsave the payslip on Process Payroll before filing or changing Tax Adjustment, Deduction or similar requests for that month."
    )


def _setup_of(db: Session, employee_id: int) -> str:
    """The payroll setup an employee is paid under ('' when no salary is set up); kept for the length of the session's unit of work."""
    kept = _cache(db)
    if ("setup-of", employee_id) not in kept:
        salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee_id))
        kept[("setup-of", employee_id)] = salary.payroll_setup if salary else ""
    return kept[("setup-of", employee_id)]


def saved_payroll_holding(db: Session, screen: str, data: dict[str, Any]) -> tuple[int, int] | None:
    """The (year, month) of the saved Salary payslip that keeps an approved request from being deleted or cancelled, or None when nothing holds it. A dated payroll request is held by
    the payslip of its own month (`request_payslip_month`); a salary change by the first saved payslip from the month of its Effective Date on, because those were worked out with the
    new salary and would no longer match it."""
    raw = data.get("employeeId")
    if not str(raw or "").isdigit():
        return None
    if screen == "salary-changes":
        effective = effective_date(data.get("values") or {})
        if effective is None:
            return None
        first = payslip_month_of(db, _setup_of(db, int(raw)), effective)
        saved = db.scalars(select(Payslip).where(Payslip.employee_id == int(raw), Payslip.payslip_type == "Salary", Payslip.status.in_(SAVED_PAYSLIP)))
        held = sorted((slip.year, slip.month) for slip in saved if (slip.year, slip.month) >= first)
        return held[0] if held else None
    if screen in PAYSLIP_REQUESTS and approved_payslip_request_message(db, screen, data):
        return request_payslip_month(db, data)
    return None


def held_message(year: int, month: int, screen: str) -> str:
    """The sentence for a request that a saved payroll holds."""
    what = "the payslip from this salary change on is saved" if screen == "salary-changes" else "its payslip is saved"
    return f"The payroll of {calendar.month_name[month]} {year} is already saved for this employee ({what}). Unsave it on Process Payroll first."


def closed_request_message(db: Session, screen: str, data: dict[str, Any]) -> str | None:
    """Taxation follows the payroll lock: a Tax Adjustment for a month whose payroll is closed may be filed, approved or deleted only with `approve:payrollunlock`."""
    if screen != "tax-adjustment":
        return None
    month = request_payslip_month(db, data)
    if month is None:
        return None
    raw = data.get("employeeId")
    salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == int(raw))) if str(raw or "").isdigit() else None
    closed = closed_setups(db, [salary.payroll_setup if salary else ""], *month)
    return closed_message(closed, *month) if closed else None


def per_day_salary(gross: Decimal, basic: Decimal, config: dict[str, Any], days_in_cycle: int) -> Decimal:
    method = str(config.get("perDayMethod") or "Method 8")
    days_in_month = Decimal(days_in_cycle)
    fixed = money(config.get("perDayDays") or 30) or Decimal(30)
    if method.startswith("Method 1"):
        return gross * 12 / 365
    if method.startswith("Method 2"):
        return gross * 12 / 260
    if method.startswith("Method 3"):
        return gross * 12 / 312
    if method.startswith("Method 4"):
        return basic / days_in_month
    if method.startswith("Method 7"):
        return gross / days_in_month
    return gross / fixed


def slab_tax(annual: Decimal, slabs: Iterable[dict[str, Any]]) -> Decimal:
    for slab in slabs or []:
        low, high = money(slab.get("from")), money(slab.get("to"))
        if low <= annual and (high == 0 or annual <= high):
            return max(ZERO, (annual - money(slab.get("exempted"))) * money(slab.get("tax")) / 100 + money(slab.get("additional")))
    return ZERO


# A payroll run asks the same questions for every employee (all approved bonuses, the recurring lists, the attendance of the cycle). Each one used to read the whole list again:
# 31 statements per person. The answers are kept for the length of the session and dropped the moment the session writes, commits or rolls back, so nothing stale is ever read.
def _cache(db: Session) -> dict[Any, Any]:
    return db.info.setdefault("payroll_cache", {})


@event.listens_for(Session, "after_flush")
@event.listens_for(Session, "after_commit")
@event.listens_for(Session, "after_rollback")
def _drop_cache(session: Session, *_args: Any) -> None:
    session.info.pop("payroll_cache", None)


def _cycle_start(db: Session, setup: str) -> int:
    kept = _cache(db)
    key = ("cycle", setup)
    if key not in kept:
        kept[key] = att.cycle_start_day(db, setup)
    return kept[key]


def _close_summary(db: Session, employee: Employee, year: int, month: int, first: date, last: date) -> Any:
    """The employee's attendance figures for the cycle: from the batch worked out for the run, else worked out for this one person."""
    found = _cache(db).get(("close", employee.id, first, last))
    return found if found is not None else att.close_summary(db, [employee], year, month, date.today(), first, last)[0]


def prefetch_attendance(db: Session, planned: list[Any], year: int, month: int) -> None:
    """Work out the attendance of everybody a run will calculate in one pass per pay cycle (the figures do not depend on the other people in the batch)."""
    groups: dict[tuple[date, date], list[Employee]] = {}
    for employee, salary, _existing, what, _why in planned:
        if what == "make" and salary is not None:
            groups.setdefault(att.period_of(_cycle_start(db, salary.payroll_setup), year, month), []).append(employee)
    kept = _cache(db)
    for (first, last), people in groups.items():
        for summary in att.close_summary(db, people, year, month, date.today(), first, last):
            kept[("close", summary.employee.id, first, last)] = summary


def _label(employee: Employee) -> str:
    return f"{employee.name} ({employee.code})"


def _records_for(db: Session, screen: str, employee: Employee) -> list[list[Any]]:
    """Rows of a per-employee payroll list whose first cell names the employee ("Name (code)")."""
    rows = []
    kept = _cache(db)
    if ("list", screen) not in kept:
        kept[("list", screen)] = [row.cells for row in db.scalars(select(ListRecord).where(ListRecord.screen == screen, ListRecord.is_deleted.is_(False)))
                                  if isinstance(row.cells, list) and row.cells and row.status != "Inactive"]
    for cells in kept[("list", screen)]:
        found = CODE.search(str(cells[0]))
        if (found and found.group(1).strip() == employee.code) or str(cells[0]).strip() == employee.name:
            rows.append(cells)
    return rows


@dataclass
class Approved:
    id: int
    values: dict[str, Any]


def approved_requests(db: Session, screen: str, employee_id: int) -> list[Approved]:
    kept = _cache(db)
    key = ("approved", screen)
    if key not in kept:
        index: dict[str, list[Approved]] = {}
        for row in db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{screen}", ListRecord.is_deleted.is_(False))):
            if row.status not in APPROVED or not row.cells or not isinstance(row.cells[0], dict):
                continue
            data = row.cells[0]
            index.setdefault(str(data.get("employeeId")), []).append(Approved(row.id, dict(data.get("values") or {})))
        kept[key] = index
    return [Approved(item.id, dict(item.values)) for item in kept[key].get(str(employee_id), [])]


def _in_range(value: Any, first: date, last: date) -> bool:
    day = leave_service.parse_day(str(value or ""))
    return bool(day) and first <= day <= last


def _in_month(value: Any, year: int, month: int) -> bool:
    day = leave_service.parse_day(str(value or ""))
    return bool(day) and day.year == year and day.month == month


def _month_of(values: dict[str, Any], year: int, month: int) -> bool:
    """Requests keyed by Year/Month (tax adjustment, profit fund) or by a date."""
    if values.get("Year") and values.get("Month"):
        months = [name.lower() for name in calendar.month_name]
        named = str(values["Month"]).strip().lower()
        number = months.index(named) if named in months else int(money(named))
        return int(money(values["Year"])) == year and number == month
    return _in_month(values.get("Date") or values.get("RequestDate"), year, month)


CAR_ALLOWANCE = "Car Allowance"
TRANSPORT_ALLOWANCE = "Transportation Allowance"


def says_car_allowance(text: Any) -> bool:
    """True when a title or payslip line names the Car Allowance, however it is spelt or qualified (Car Allowance, car-allowance Standard, Arrears Car Allowance Difference ...)."""
    return "carallowance" in re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def says_transport_allowance(text: Any) -> bool:
    """The same for the Transportation Allowance, also written Transport Allowance (Transport Allowance Standard, Transportation Allowance Arrears Difference ...)."""
    squashed = re.sub(r"[^a-z0-9]", "", str(text or "").lower())
    return "transportationallowance" in squashed or "transportallowance" in squashed


def allowance_label(values: dict[str, Any]) -> str:
    """The payslip line of an approved Allowance request: "Allowance: <Title>".

    A Title that is empty or only says "Allowance" says nothing, so the Allowance Type names the line (Car Allowance, Transportation Allowance ...). A Car Allowance whose Title does
    not name the car (Standard, Difference, Arrears ...) is marked "(Car Allowance)", and the same for the Transportation Allowance. The Process Payroll sheet (`payslip_sheet.py`) adds every
    line that says Car Allowance, and every line that says Transportation Allowance, whatever else it says (Standard, Difference, Arrears Standard, Arrears Difference), into one column each."""
    title = str(values.get("Title") or "").strip()
    kind = str(values.get("AllowanceType") or "").strip()
    if kind and title.lower() in ("", "allowance"):
        title = kind
    elif (kind.lower() == CAR_ALLOWANCE.lower() and not says_car_allowance(title)) or (kind.lower() == TRANSPORT_ALLOWANCE.lower() and not says_transport_allowance(title)):
        title = f"{title} ({kind})"
    return f"Allowance: {title}".strip()


@dataclass
class Slip:
    employee: Employee
    gross: Decimal = ZERO
    earnings: list[list[Any]] = field(default_factory=list)
    additions: list[list[Any]] = field(default_factory=list)
    deductions: list[list[Any]] = field(default_factory=list)
    deduction_kinds: list[str] = field(default_factory=list)  # per deductions line: "" for a line the system makes, else the request's Deduction Type ("Other" when it has none)
    addition_kinds: list[str] = field(default_factory=list)  # the same for additions: the Allowance Type of an Allowance request ("Other" when it has none); the sheet files a line by it
    employer: list[list[Any]] = field(default_factory=list)
    taxable_extra: Decimal = ZERO
    tax: Decimal = ZERO
    held: bool = False
    loans: dict[str, str] = field(default_factory=dict)
    legacy_loan: dict[str, str] = field(default_factory=dict)  # {"installment", "balance"} of a loan carried over from the previous system, balance after this month
    attendance: dict[str, Any] = field(default_factory=dict)

    @property
    def total_additions(self) -> Decimal:
        return sum((money(amount) for _, amount in self.additions), ZERO)

    @property
    def total_deductions(self) -> Decimal:
        return sum((money(amount) for _, amount in self.deductions), ZERO)

    @property
    def net(self) -> Decimal:
        return self.gross + self.total_additions - self.total_deductions - self.tax


def _loan_repaid(db: Session, employee_id: int, loan_id: int, before: tuple[int, int]) -> Decimal:
    total = ZERO
    for slip in db.scalars(select(Payslip).where(Payslip.employee_id == employee_id)):
        if (slip.year, slip.month) < before and slip.status != "Rejected":
            total += money(((slip.lines or {}).get("loans") or {}).get(str(loan_id)))
    return total


def legacy_loan_figures(slip: Payslip) -> dict[str, Any] | None:
    """The loan figures a payslip carries: `loan` on a payslip loaded from the previous system, `legacy_loan` on one this system made while that loan was still running."""
    lines = slip.lines or {}
    figures = lines.get("legacy_loan") or lines.get("loan")
    return figures if isinstance(figures, dict) and figures else None


def _legacy_loan(db: Session, employee_id: int, year: int, month: int) -> tuple[Decimal, Decimal]:
    """(monthly instalment, balance still to repay before this month) of a loan the employee took in the previous system and has not finished repaying.

    The previous system's Payroll Summary gives each month's Loan Installment and the Loan Balance left after that month's deduction. The latest payslip before this month
    that carries these figures (imported, or made here and carrying them on) is the schedule: this month takes one instalment, never more than the balance."""
    before = year * 100 + month
    rows = db.scalars(select(Payslip).where(Payslip.employee_id == employee_id, Payslip.status != "Rejected", Payslip.year * 100 + Payslip.month < before)
                      .order_by(Payslip.year.desc(), Payslip.month.desc(), Payslip.id.desc()))
    for slip in rows:
        figures = legacy_loan_figures(slip)
        if figures:
            return money(figures.get("installment")), money(figures.get("balance"))
    return ZERO, ZERO


def _adjusted_loan(loan: dict[str, Any], adjustments: list[Approved], year: int, month: int) -> tuple[Decimal, Decimal]:
    """(loan amount, monthly instalment) for one month after the approved Loan Adjustment requests that name this loan.

    A permanent change counts from its month onward; a temporary change to the repayment amount only in its own month."""
    total, monthly = money(loan.get("LoanAmount")), money(loan.get("MonthlyRepaymentAmount"))
    title = str(loan.get("Title") or "").strip().lower()
    dated = []
    for adj in adjustments:
        day = leave_service.parse_day(str(adj.values.get("Date") or ""))
        if day and str(adj.values.get("Loan") or "").strip().lower() == title and str(adj.values.get("LoanKind") or "General Loan") == "General Loan":
            dated.append((day, adj.values))
    for day, values in sorted(dated, key=lambda pair: pair[0]):
        if (day.year, day.month) > (year, month):
            continue
        signed = money(values.get("Amount")) * (1 if values.get("Operation") == "Increment" else -1)
        kind = str(values.get("AdjustmentType") or "")
        if kind.startswith("Temporary"):
            if (day.year, day.month) == (year, month):
                monthly += signed
        else:
            if "Loan Amount" in kind:
                total += signed
            if "Repayment Amount" in kind:
                monthly += signed
    return max(ZERO, total), max(ZERO, monthly)


def calculate(db: Session, employee: Employee, salary: EmployeeSalary, year: int, month: int) -> Slip:
    config = settings(db, salary.payroll_setup)
    first, last = att.period_of(_cycle_start(db, salary.payroll_setup), year, month)
    gross = r2(money(salary.monthly_gross))
    basic = r2(gross * money(config.get("basicPercent") or 100) / 100)
    slip = Slip(employee, gross=gross)
    slip.earnings.append(["Basic Salary", str(basic)])
    for line in config.get("allowances") or []:
        kind, amount = str(line.get("type") or ""), money(line.get("amount"))
        value = amount if kind == "Fixed Amount" else (basic * amount / 100 if "Basic" in kind else gross * 12 * amount / 100 / 12)
        if line.get("title") and value:
            slip.earnings.append([str(line["title"]), str(r2(value))])
    per_day = per_day_salary(gross, basic, config, (last - first).days + 1)
    hourly = per_day / (money(config.get("otHours") or 8) or Decimal(8))
    details = salary.details or {}

    summary = _close_summary(db, employee, year, month, first, last)
    slip.attendance = {"paid_days": str(summary.paid), "absent": summary.absent, "lwop": str(summary.lwop), "penalty": str(summary.penalty), "total_days": summary.total,
                       # the counts the Employee Payslip Detail sheet shows (services/payslip_sheet.py)
                       "present": summary.present, "leave": str(summary.lwp), "sandwich": summary.sandwich, "on_holiday": summary.on_holiday, "off_days": summary.holidays,
                       "gazetted": summary.gazetted, "special": summary.special}
    present_share = summary.paid / summary.total if summary.total else Decimal(1)

    def add(label: str, amount: Decimal, taxable: bool = False, kind: str = "") -> None:
        if amount:
            slip.additions.append([label, str(r2(amount))])
            slip.addition_kinds.append(kind)
            if taxable:
                slip.taxable_extra += amount

    def deduct(label: str, amount: Decimal, kind: str = "") -> None:
        if amount:
            slip.deductions.append([label, str(r2(amount))])
            slip.deduction_kinds.append(kind)

    # Recurring allowances: employee, title, type, amount, incMonthly, condition, taxable, taxPct, startMonth, startYear, ...
    for cells in _records_for(db, "payroll-recurring-allowance", employee):
        cells = [*cells, *[""] * 12]
        if cells[4] != "Yes":
            continue
        start_month, start_year = str(cells[8] or "None"), str(cells[9] or "None")
        if start_year != "None" and start_month != "None":
            months = list(calendar.month_name)
            if (int(money(start_year)), months.index(start_month) if start_month in months else 1) > (year, month):
                continue
        amount = money(cells[3]) * (present_share if cells[5] == "Only For Present Days" else 1)
        add(str(cells[1] or cells[2]), amount, cells[6] == "Yes")
    # Recurring deductions: employee, title, type, condition, taxable, amount, description
    for cells in _records_for(db, "payroll-recurring-deduction", employee):
        cells = [*cells, *[""] * 8]
        deduct(str(cells[1] or cells[2]), money(cells[5]) * (present_share if cells[3] == "Only For Present Days" else 1))
    # Payroll setup recurring deduction lines (EOBI, ...)
    for line in config.get("deductions") or []:
        kind, amount = str(line.get("type") or ""), money(line.get("amount"))
        value = amount if kind == "Fixed Amount" else (gross * amount / 100 if "Monthly" in kind else gross * 12 * amount / 100 / 12)
        if line.get("title") and value:
            deduct(str(line["title"]), value)
            if money(line.get("employer")):
                slip.employer.append([f"{line['title']} (Employer)", str(r2(value * money(line.get('employer')) / 100))])

    for item in approved_requests(db, "allowance", employee.id):
        if _in_range(item.values.get("Date"), first, last):
            add(allowance_label(item.values), money(item.values.get("Amount")), item.values.get("IsTaxable") == "Yes", str(item.values.get("AllowanceType") or "Other"))
    for item in approved_requests(db, "bonus", employee.id):
        if _in_range(item.values.get("Date"), first, last):
            kind, amount = str(item.values.get("BonusType") or "Fixed Amount"), money(item.values.get("Amount"))
            value = gross * amount / 100 if "Gross" in kind else basic * amount / 100 if "Basic" in kind else amount
            add(f"Bonus: {item.values.get('Title') or ''}".strip(), value, item.values.get("IsTaxable") == "Yes")
    for item in approved_requests(db, "commission", employee.id):
        if _in_range(item.values.get("Date"), first, last):
            add(f"Commission: {item.values.get('Title') or ''}".strip(), money(item.values.get("Amount")), True)
    for item in approved_requests(db, "reimbursement", employee.id):
        if _in_range(item.values.get("Date"), first, last) and item.values.get("IncludeInPayslip") == "Yes":
            add(f"Reimbursement: {item.values.get('Title') or ''}".strip(), money(item.values.get("Amount")))
    if config.get("calculateOvertime", "Yes") == "Yes":
        for item in approved_requests(db, "overtime-request", employee.id):
            if _in_range(item.values.get("Date"), first, last):
                # Each overtime kind uses its own Fixed Amount or the shared times-per-hour rate (Salary Setup).
                kinds = (
                    ("WeekdayHours", "wdOtRate", "wdOtFixed"),
                    ("HolidayHours", "holidayOtRate", "holidayOtFixed"),
                    ("GazettedHours", "ghOtRate", "ghOtFixed"),
                    ("SpecialHours", "shOtRate", "shOtFixed"),
                )
                total_hours = ZERO
                amount = ZERO
                for hours_key, rate_key, fixed_key in kinds:
                    hours = money(item.values.get(hours_key))
                    if not hours:
                        continue
                    total_hours += hours
                    if details.get(rate_key) == "Fixed Amount":
                        rate = money(details.get(fixed_key) or details.get("otFixedRate"))
                    else:
                        rate = hourly * (money(details.get("otTimes") or 1) or 1)
                    amount += hours * rate
                if total_hours:
                    add(f"Overtime ({total_hours} h)", amount, config.get("otTaxable") == "Yes")
    for item in approved_requests(db, "leave-encashment", employee.id):
        if _in_range(item.values.get("Date"), first, last) and item.values.get("IncludeInPayslip") == "Yes":
            add(f"Leave Encashment ({item.values.get('Days') or 0} days)", money(item.values.get("Days")) * per_day, True)
    for item in approved_requests(db, "deduction", employee.id):
        if _in_range(item.values.get("Date"), first, last):
            deduct(f"Deduction: {item.values.get('Title') or item.values.get('DeductionType') or ''}".strip(), money(item.values.get("Amount")), str(item.values.get("DeductionType") or "Other"))
    for item in approved_requests(db, "advance-salary", employee.id):
        if _in_range(item.values.get("Date"), first, last):
            deduct(f"Advance Salary: {item.values.get('Title') or ''}".strip(), money(item.values.get("Amount")))
    adjustments = approved_requests(db, "loan-adjustment", employee.id)
    for item in approved_requests(db, "loan-request", employee.id):
        start = leave_service.parse_day(str(item.values.get("RepaymentStartDate") or ""))
        if not start or start > last:
            continue
        total, monthly = _adjusted_loan(item.values, adjustments, year, month)
        remaining = total - _loan_repaid(db, employee.id, item.id, (year, month))
        installment = max(ZERO, min(monthly, remaining))
        if installment > 0:
            deduct(f"Loan: {item.values.get('Title') or ''}".strip(), installment)
            slip.loans[str(item.id)] = str(r2(installment))
    # A loan from the previous system that is still pending (balance left): its instalment comes off every month until the balance is cleared, with no request behind it.
    monthly, balance = _legacy_loan(db, employee.id, year, month)
    if monthly > 0 and balance > 0:
        installment = min(monthly, balance)
        deduct("Loan", installment)
        slip.legacy_loan = {"installment": str(r2(monthly)), "balance": str(r2(balance - installment))}
    # Provident fund / VPS: employee, fund, method, employeeShare, orgShare, ...
    for cells in _records_for(db, "payroll-fund", employee):
        cells = [*cells, *[""] * 6]
        method = str(cells[2])
        base = basic if "Basic" in method else gross if "Gross" in method else None
        share = (base * money(cells[3]) / 100) if base is not None else money(cells[3])
        org = (base * money(cells[4]) / 100) if base is not None else money(cells[4])
        deduct(f"{cells[1] or 'Provident Fund'} (Employee Share)", share)
        if org:
            slip.employer.append([f"{cells[1] or 'Provident Fund'} (Employer Share)", str(r2(org))])
    if config.get("autoAbsence") == "Yes":
        days = Decimal(summary.absent) + summary.lwop + summary.penalty
        deduct(f"Absent / LWOP / Penalty ({days} days)", days * per_day)
    # Joined in the middle of the cycle: only the days from the joining date are paid, so the rest of the monthly salary is taken off as "Pre Joining Date Deduction"
    # (the line FlowHCM prints; the payslip reports show it as days not earned, not as a deduction).
    joined = leave_service.parse_day(employee.joining_date)
    if joined and joined > first:
        employed = Decimal(max(0, (last - joined).days + 1))
        deduct("Pre Joining Date Deduction", max(ZERO, gross - employed * per_day))

    annual_tax = slab_tax(gross * 12 + slip.taxable_extra, config.get("taxSlabs") or [])
    credits = ZERO
    for item in approved_requests(db, "tax-adjustment", employee.id):
        if _month_of(item.values, year, month):
            credits += money(item.values.get("Amount"))
    slip.tax = r2(max(ZERO, annual_tax / 12 - credits))
    for item in approved_requests(db, "hold-salary", employee.id):
        start = leave_service.parse_day(str(item.values.get("FromDate") or ""))
        if start and start <= last:
            slip.held = True
    return slip


def approval_levels(db: Session) -> int:
    """How many different people must approve a payslip: the number of levels of the "Employee Payslips" chain (1 when it is not multi-level)."""
    row = db.scalar(select(SettingValue).where(SettingValue.screen == CHAINS, SettingValue.field == "employee-payslips"))
    try:
        chain = json.loads(row.value) if row else {}
    except ValueError:
        return 1
    levels = chain.get("levels") if isinstance(chain, dict) and chain.get("mode") == "multi" else None
    return max(1, len(levels)) if isinstance(levels, list) else 1


def chain_mode(db: Session, key: str) -> str:
    row = db.scalar(select(SettingValue).where(SettingValue.screen == CHAINS, SettingValue.field == key))
    try:
        return json.loads(row.value).get("mode", "") if row else ""
    except (ValueError, AttributeError):
        return ""


def plan(db: Session, employees: list[Employee], year: int, month: int, setup: str) -> list[tuple[Employee, EmployeeSalary | None, Payslip | None, str, str]]:
    """Who a run looks at: (employee, salary, payslip already there, what to do, why). What to do is "make" (calculate a payslip), "skip" (say why in the notes), "saved" (the
    month's Salary payslip is already saved: it is final, so it is neither calculated again nor listed in the Run Payroll preview, and nothing approved later (loan adjustment,
    deduction, ...) reaches it; Unsave puts the person back on the run list) or "away" (joins after the pay period: no payslip, and a Pending one from an earlier run is taken away).
    People outside the chosen payroll setup are not listed at all."""
    salaries = {s.employee_id: s for s in db.scalars(select(EmployeeSalary).where(EmployeeSalary.employee_id.in_([e.id for e in employees])))}
    out = []
    for employee in employees:
        salary = salaries.get(employee.id)
        if not salary or (setup and salary.payroll_setup != setup):
            # With a payroll setup chosen only that company's people are reported: a setup is named after the employee group it pays.
            if not salary and (not setup or employee.employee_group.strip().lower() == setup.strip().lower()):
                out.append((employee, None, None, "skip", f"({employee.code}) {employee.name}: no salary setup"))
            continue
        if db.scalar(select(Payslip.id).where(Payslip.employee_id == employee.id, Payslip.year == year, Payslip.month == month, Payslip.payslip_type == "FnF")):
            out.append((employee, salary, None, "skip", f"({employee.code}) {employee.name}: final settlement already covers this month"))
            continue
        existing = db.scalar(select(Payslip).where(Payslip.employee_id == employee.id, Payslip.year == year, Payslip.month == month, Payslip.payslip_type == "Salary"))
        if existing and existing.status in APPROVED:
            out.append((employee, salary, existing, "saved", f"({employee.code}) {employee.name}: payslip already approved"))
            continue
        if existing and (existing.lines or {}).get("edited"):
            out.append((employee, salary, existing, "saved", f"({employee.code}) {employee.name}: payslip was edited by HR; unsave it first to calculate it again"))
            continue
        joined = leave_service.parse_day(employee.joining_date)
        if joined and joined > att.period_of(_cycle_start(db, salary.payroll_setup), year, month)[1]:
            out.append((employee, salary, existing, "away", f"({employee.code}) {employee.name}: joins on {joined.strftime('%d-%b-%Y')}, after this pay period"))
            continue
        if existing:
            out.append((employee, salary, existing, "saved", f"({employee.code}) {employee.name}: payslip already saved; unsave it first to calculate it again"))
            continue
        out.append((employee, salary, existing, "make", ""))
    return out


def run(db: Session, employees: list[Employee], year: int, month: int, setup: str, by: str) -> tuple[list[Payslip], list[str]]:
    apply_due_changes(db, [e.id for e in employees], year, month)
    db.flush()
    auto = chain_mode(db, "employee-payslips") == "auto"
    made, skipped = [], []
    planned = plan(db, employees, year, month, setup)
    prefetch_attendance(db, planned, year, month)
    for employee, salary, existing, what, why in planned:
        if what in ("skip", "saved"):
            skipped.append(why)
            continue
        if what == "away":
            # Joins after the pay period ends: no payslip for this month (a Pending one from an earlier run is taken away).
            if existing:
                db.delete(existing)
            skipped.append(why)
            continue
        slip = calculate(db, employee, salary, year, month)
        row = existing or Payslip(employee_id=employee.id, year=year, month=month, payslip_type="Salary")
        if existing is None:
            db.add(row)
        row.payroll_setup, row.payslip_period = salary.payroll_setup, "Monthly Payslip"
        row.gross, row.additions, row.deductions, row.tax = slip.gross, r2(slip.total_additions), r2(slip.total_deductions), slip.tax
        row.net = r2(slip.net)
        row.lines = {"earnings": slip.earnings, "additions": slip.additions, "deductions": slip.deductions, "employer": slip.employer,
                     "loans": slip.loans, "attendance": slip.attendance, "monthly_salary": str(salary.monthly_gross)}
        if any(slip.deduction_kinds):
            row.lines["deduction_kinds"] = slip.deduction_kinds
        if any(slip.addition_kinds):
            row.lines["addition_kinds"] = slip.addition_kinds
        if slip.legacy_loan:
            row.lines["legacy_loan"] = slip.legacy_loan
        row.held, row.disbursed, row.created_by = slip.held, False, by
        row.status = "Approved" if auto else "Pending"
        row.approvals = [{"by": "Auto Approved", "status": "Approved"}] if auto else []
        made.append(row)
    return made, skipped


# ---- Employee details on a payslip -----------------------------------------------------------------------------------
# A payslip shows the employee's details (station, department, designation, ...) as they are now until it is disbursed; Disburse keeps a copy in `lines.employee` and from then
# on the payslip, its sheet and the payslip reports show that copy, so a later change reaches the next month's payslip and never one that was paid. Reversing the
# disbursement removes the copy, and the payslip follows the employee again.
FROZEN_FIELDS = ("code", "punch", "name", "cnic", "employment_status", "country", "province", "city", "area", "station", "sub_department", "employee_group", "designation", "division",
                 "grade", "joining_date", "vendor")


def freeze_details(slip: Payslip, employee: Employee) -> None:
    """Keep the employee's details as they are now on the payslip (called when it is disbursed)."""
    copy = {name: getattr(employee, name) for name in FROZEN_FIELDS}
    copy["department"] = employee.department.name if employee.department else ""
    slip.lines = {**(slip.lines or {}), "employee": copy}


def thaw_details(slip: Payslip) -> None:
    """Drop the copy (the disbursement was reversed): the payslip shows the employee's current details again."""
    if (slip.lines or {}).get("employee") is not None:
        slip.lines = {key: value for key, value in (slip.lines or {}).items() if key != "employee"}


class _PaidEmployee:
    """The employee as a disbursed payslip saw them: the kept details, everything else (id, bank, ...) from the live record."""

    def __init__(self, employee: Employee, copy: dict[str, Any]) -> None:
        self._employee, self._copy = employee, copy

    def __getattr__(self, name: str) -> Any:
        if name == "department":
            return SimpleNamespace(name=self._copy["department"]) if self._copy.get("department") else None
        if name in self._copy:
            return self._copy[name]
        return getattr(self._employee, name)


def as_paid(slip: Payslip, employee: Employee) -> Employee:
    """The employee to show beside this payslip: the live record, or (a disbursed payslip) the details kept at disbursement."""
    copy = (slip.lines or {}).get("employee") if slip.disbursed else None
    return _PaidEmployee(employee, copy) if isinstance(copy, dict) else employee  # type: ignore[return-value]


def joined_after_period(db: Session, slip: Payslip, employee: Employee, starts: dict[str, int] | None = None) -> bool:
    """Whether the employee joined after the pay period of this payslip ended (so they have no pay in it). A Pending payslip like that is a leftover of an earlier run: reports and
    sheets leave it out, and Run Payroll takes it away. `starts` keeps the Month Start Day of each payroll setup between calls."""
    joined = leave_service.parse_day(employee.joining_date)
    if joined is None:
        return False
    starts = starts if starts is not None else {}
    if slip.payroll_setup not in starts:
        starts[slip.payroll_setup] = att.cycle_start_day(db, slip.payroll_setup)
    return joined > att.period_of(starts[slip.payroll_setup], slip.year, slip.month)[1]


def preview(db: Session, employees: list[Employee], year: int, month: int, setup: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Process Payroll > Preview: the payslips a run would make, worked out and not saved (the caller rolls back: due salary changes are applied to get the same figures as the run).
    Each line has the Earnings, Others (additions) and Deductions (income tax last) of the payslip and the total salary, which is negative when the deductions are more than the pay."""
    apply_due_changes(db, [e.id for e in employees], year, month)
    db.flush()
    out, notes = [], []
    planned = plan(db, employees, year, month, setup)
    prefetch_attendance(db, planned, year, month)
    for employee, salary, existing, what, why in planned:
        if what == "saved":
            continue  # already saved: it is on the saved list below, not on the run list
        if what != "make":
            notes.append(why)
            continue
        slip = calculate(db, employee, salary, year, month)
        deductions = [[label, str(amount)] for label, amount in slip.deductions] + ([["Tax", str(slip.tax)]] if slip.tax else [])
        net = r2(slip.net)
        remarks = []
        if net < 0:
            remarks.append("The deductions are more than the pay: the total salary is negative.")
        if slip.held:
            remarks.append("Salary is on hold (an approved Hold Salary request).")
        if any(str(label).startswith("Pre Joining") for label, _ in slip.deductions):
            remarks.append(f"Joined on {employee.joining_date}: paid from the joining date.")
        out.append({"employee_id": employee.id, "payroll_setup": salary.payroll_setup, "payslip_period": "Monthly Payslip", "annual_salary": str(r2(slip.gross * 12)),
                    "earnings": [[label, str(amount)] for label, amount in slip.earnings], "others": [[label, str(amount)] for label, amount in slip.additions], "deductions": deductions,
                    "earnings_total": str(r2(slip.gross)), "others_total": str(r2(slip.total_additions)), "deductions_total": str(r2(slip.total_deductions + slip.tax)), "net": str(net),
                    "held": slip.held, "existing_status": existing.status if existing is not None else "", "remarks": remarks})
    return out, notes

POSITIVE_AMOUNTS = {
    "advance-salary": "Amount", "allowance": "Amount", "deduction": "Amount", "bonus": "Amount", "commission": "Amount", "reimbursement": "Amount",
    "pf-withdrawal": "Amount", "gratuity-withdrawal": "Amount", "salary-changes": "Amount", "loan-request": "LoanAmount",
}


def fill_deduction_from_days(db: Session, screen: str, data: dict[str, Any]) -> None:
    """Employee Deduction (the Add Deduction form's Count field, and the Excel template's row with Amount 0 and a Count of days) (for example 1 day of "LWP Deduction"). Such a row is a deduction of that many days of the
    employee's pay, so the Amount is worked out here as Count x the employee's per-day salary (the payroll setup's Per Day method, a month being 30 days). A row with an Amount
    keeps it. Raises ValueError when the employee has no salary to work the days from."""
    if screen != "deduction":
        return
    values = data.get("values") or {}
    days = money(values.get("Count"))
    if money(values.get("Amount")) > ZERO:
        return
    if days <= ZERO:
        if not str(values.get("Amount") or "").strip():
            raise ValueError("Enter the Amount, or the Count of days to work the amount out from.")
        return  # an Amount of 0 is refused by check_request
    raw = data.get("employeeId")
    salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == int(raw))) if str(raw or "").isdigit() else None
    if salary is None or money(salary.monthly_gross) <= ZERO:
        raise ValueError("The employee has no salary on file, so the days cannot be turned into an amount. Enter the Amount.")
    config = settings(db, salary.payroll_setup)
    gross = r2(money(salary.monthly_gross))
    basic = r2(gross * money(config.get("basicPercent") or 100) / 100)
    data["values"] = {**values, "Amount": str(r2(per_day_salary(gross, basic, config, att.PAY_DAYS) * days))}


MAX_REQUEST_AMOUNT = Decimal("100000000")  # no single request moves more than this (a typing slip or a planted figure stops here)


def check_request(screen: str, data: dict[str, Any]) -> None:
    """Sanity checks on a new payroll request; raises ValueError with a message for the user."""
    values = data.get("values") or {}
    key = POSITIVE_AMOUNTS.get(screen)
    if key and str(values.get(key) or "").strip():
        if money(values.get(key)) <= ZERO:
            raise ValueError("The amount must be greater than zero.")
        if money(values.get(key)) > MAX_REQUEST_AMOUNT:
            raise ValueError(f"The amount cannot be more than {MAX_REQUEST_AMOUNT:,.0f}.")
    if screen == "employee-resignation":
        resigned, last = leave_service.parse_day(values.get("ResignationDate")), leave_service.parse_day(values.get("LastWorkingDate"))
        if resigned and last and last < resigned:
            raise ValueError("The last working date cannot be before the resignation date.")


# Company rules for loans and advances: confirmed staff only, everything outstanding together up to one gross salary, repaid within 5 months.
LOAN_MAX_MONTHS = 5
LOAN_CAP_GROSS_MULTIPLE = 1
NOT_CONFIRMED = {"probation", "probationary", "notice period"}
OPEN_STATES = ("Pending", "Approved", "Forcefully Approved")


def _open_requests(db: Session, screen: str, employee_id: int) -> list[tuple[ListRecord, dict[str, Any]]]:
    found = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{screen}", ListRecord.is_deleted.is_(False), ListRecord.status.in_(OPEN_STATES))):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if str(data.get("employeeId")) == str(employee_id):
            found.append((row, dict(data.get("values") or {})))
    return found


def outstanding_borrowing(db: Session, employee_id: int, today: date | None = None) -> Decimal:
    """Loan balances still to repay plus advances not yet recovered (this month or later), counting requests still waiting for approval."""
    today = today or date.today()
    total = ZERO
    for row, values in _open_requests(db, "loan-request", employee_id):
        total += max(ZERO, money(values.get("LoanAmount")) - _loan_repaid(db, employee_id, row.id, (9999, 12)))
    for _, values in _open_requests(db, "advance-salary", employee_id):
        when = leave_service.parse_day(str(values.get("Date") or ""))
        if when is None or (when.year, when.month) >= (today.year, today.month):
            total += money(values.get("Amount"))
    return total


def check_borrowing(db: Session, screen: str, data: dict[str, Any]) -> None:
    """Raise ValueError when a new loan or advance breaks the company's lending rules."""
    if screen not in ("loan-request", "advance-salary"):
        return
    try:
        employee = db.get(Employee, int(data.get("employeeId")))
    except (TypeError, ValueError):
        return
    if employee is None:
        return
    if (employee.employment_status or "").strip().lower() in NOT_CONFIRMED:
        raise ValueError("Loans and advances are only for confirmed employees.")
    values = data.get("values") or {}
    amount = money(values.get("LoanAmount" if screen == "loan-request" else "Amount"))
    if screen == "loan-request":
        monthly = money(values.get("MonthlyRepaymentAmount"))
        if monthly > ZERO and -(-amount // monthly) > LOAN_MAX_MONTHS:
            raise ValueError(f"A loan must be repaid within {LOAN_MAX_MONTHS} months: the monthly repayment must be at least {r2(amount / LOAN_MAX_MONTHS)}.")
    salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee.id))
    if salary is None or money(salary.monthly_gross) <= ZERO:
        return  # no salary on file to measure against
    cap = money(salary.monthly_gross) * LOAN_CAP_GROSS_MULTIPLE
    owed = outstanding_borrowing(db, employee.id)
    if owed + amount > cap:
        raise ValueError(f"Loans and advances together cannot exceed one monthly gross salary ({r2(cap)}). Already outstanding: {r2(owed)}; this request: {r2(amount)}.")


def _apply_change(salary: EmployeeSalary, values: dict[str, Any]) -> None:
    amount = money(values.get("Amount"))
    salary.monthly_gross = max(ZERO, salary.monthly_gross + (amount if values.get("AmountType", "Incremented") == "Incremented" else -amount))


def effective_date(values: dict[str, Any]) -> date | None:
    """The day a salary change takes effect: its Effective Date (older requests and uploads only have the request Date)."""
    return leave_service.parse_day(values.get("EffectiveDate")) or leave_service.parse_day(values.get("Date"))


def release_saved_payslips(db: Session, employee_id: int, effective: date) -> int:
    """A salary change takes effect from its month, so the saved payslips of that month and later that are not disbursed yet (and whose payroll is still open) are taken away, like
    Unsave: the employee is on the Run Payroll list again and the run uses the new salary. Disbursed payslips are never touched; the change reaches the next one."""
    taken, starts = 0, (effective.year, effective.month)
    for slip in db.scalars(select(Payslip).where(Payslip.employee_id == employee_id, Payslip.payslip_type == "Salary")):
        if (slip.year, slip.month) < starts or slip.disbursed or closed_setups(db, [slip.payroll_setup], slip.year, slip.month):
            continue
        db.delete(slip)
        taken += 1
    return taken


def apply_approved(db: Session, screen: str, data: dict[str, Any]) -> None:
    """A final approval of a salary change updates the employee's monthly gross salary from its Effective Date: now when that day has come, otherwise in the payroll run of its
    month. Payslips already saved (not disbursed) from that month on are taken back so the run picks the change up."""
    if screen != "salary-changes":
        return
    try:
        employee_id = int(data.get("employeeId"))
        salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee_id))
    except (TypeError, ValueError):
        return
    values = data.get("values") or {}
    if salary is None:
        return
    effective = effective_date(values)
    if effective:
        data["released"] = release_saved_payslips(db, employee_id, effective)
    if effective and effective > date.today():
        data["applied"] = False  # picked up by the payroll run of the month it takes effect (see apply_due_changes)
        return
    before = salary.monthly_gross
    _apply_change(salary, values)
    data.update(applied=True, grossBefore=str(before), grossAfter=str(salary.monthly_gross))


def revert_salary_change(db: Session, data: dict[str, Any]) -> bool:
    """Undo an approved salary change that was already applied (called when HR cancels or deletes it, only while no payslip used it): the monthly gross goes back to what it was.
    The salary kept before and after the change is used when the salary is still the one the change made; otherwise the amount is taken off (or put back) again. A change that
    was never applied (its Effective Date has not come) has nothing to undo, and neither has a change imported from the previous system (`legacy`: the salary was imported as it
    stood, this system never applied the change to it)."""
    if data.get("applied") is not True or data.get("legacy"):
        return False
    try:
        salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == int(data.get("employeeId"))))
    except (TypeError, ValueError):
        return False
    if salary is None:
        return False
    current, values = salary.monthly_gross, data.get("values") or {}
    if data.get("grossBefore") is not None and data.get("grossAfter") is not None and money(data["grossAfter"]) == current:
        restored = money(data["grossBefore"])
    else:
        amount = money(values.get("Amount"))
        restored = max(ZERO, current - (amount if values.get("AmountType", "Incremented") == "Incremented" else -amount))
    salary.monthly_gross = restored
    data["applied"] = False
    data["reverted"] = {"from": str(current), "to": str(restored)}
    return True


def apply_due_changes(db: Session, employee_ids: list[int], year: int, month: int) -> None:
    """Approved salary changes dated in the future are applied once a payroll month reaches their date."""
    month_end = date(year, month, calendar.monthrange(year, month)[1])
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == "req:salary-changes", ListRecord.is_deleted.is_(False))):
        if row.status not in APPROVED or not row.cells or not isinstance(row.cells[0], dict) or row.cells[0].get("applied") is not False:
            continue
        data = dict(row.cells[0])
        values = data.get("values") or {}
        effective = effective_date(values)
        if str(data.get("employeeId")) not in {str(i) for i in employee_ids} or not effective or effective > month_end:
            continue
        salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == int(data["employeeId"])))
        if salary is not None:
            before = salary.monthly_gross
            _apply_change(salary, values)
            data.update(grossBefore=str(before), grossAfter=str(salary.monthly_gross))
        data["applied"] = True
        row.cells = [data]

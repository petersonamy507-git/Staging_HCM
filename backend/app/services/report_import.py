"""Reading the payroll and attendance report exports of the previous system.

Five workbooks, each recognised by its title (see ``xlsx_import.kind_of``):

* Payroll Summary    -> one approved payslip per employee and month (all deduction columns kept as payslip lines)
* Salary Sheet       -> each employee's monthly salary and bank details, plus attendance days on that month's payslip
* Salary Change      -> approved salary-change requests (history); the latest change sets the current salary
* Attendance Detail  -> punches, the day-by-day shifts (as schedule templates), approved leave days, and the shift plan
* Payroll Comparison -> read only: its totals are checked against the payslips already loaded

Every import can be repeated: payslips, requests and schedules created here carry a marker and are replaced, and
nothing entered any other way is touched. The workbooks hold personal data, so only counts are ever returned.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import AttendanceDay, Employee, EmployeeSalary, ListRecord, Payslip, ScheduleTemplate, SettingValue, WorkSchedule
from app.services import attendance as att
from app.services.employer_banks import employee_bank
from app.services import leave as leave_service
from app.services import entity as entity_service
from app.services import request_who
from app.services.xlsx_import import MONTHS, clean, header_at, text

ACTOR = "Legacy import"
ZERO = Decimal("0.00")
MONTH_NAMES = list(MONTHS)


# ---------------------------------------------------------------------------------------------------------------
# reading helpers

def amount(value: Any) -> Decimal:
    """Money from a cell: a number, '65000.00', '1,234' or '(192,499)' (negative); blanks and '-' are zero."""
    raw = text(value).replace(",", "")
    if raw in ("", "-", "--"):
        return ZERO
    negative = raw.startswith("(") and raw.endswith(")")
    try:
        found = Decimal(raw.strip("()")).quantize(Decimal("0.01"))
    except InvalidOperation:
        return ZERO
    return -found if negative else found


def title_month(rows: list[list], pattern: str = r"([A-Za-z]+)\s+(\d{4})") -> tuple[int, int] | None:
    """(year, month) from a report's subtitle such as 'For The Month of  September 2026'."""
    for row in rows[:6]:
        for cell in row:
            for name, year in re.findall(pattern, text(cell)):
                if name in MONTHS:
                    return int(year), MONTHS[name]
    return None


def day_of(value: Any) -> date | None:
    raw = text(value)
    for fmt in ("%d/%b/%Y", "%Y-%m-%d", "%d-%b-%Y", "%d %B, %Y", "%d %B %Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def clock(value: Any) -> str:
    """'08:58:32 PM' -> '20:58'; '', '--' and a bare '00:00:00' (the old system's 'nothing') -> ''."""
    raw = text(value)
    try:
        return datetime.strptime(raw, "%I:%M:%S %p").strftime("%H:%M")
    except ValueError:
        return ""


def grid(rows: list[list]) -> list[list]:
    """Every row padded to the widest one (short rows and empty rows are common in a report)."""
    width = max((len(row) for row in rows), default=0)
    return [list(row) + [None] * (width - len(row)) for row in rows]


def columns(rows: list[list], first: str) -> tuple[int, dict[str, int]]:
    start = header_at(rows, first)
    header = [text(cell) for cell in rows[start]]
    return start, {name: index for index, name in enumerate(header) if name}


class Employees:
    """Employees by code, tolerant of the old system's leading zeros ('021-10-1505' is '21-10-1505')."""

    def __init__(self, db: Session) -> None:
        self.by_code: dict[str, Employee] = {}
        for employee in db.scalars(select(Employee)):
            self.by_code[employee.code] = employee
            self.by_code.setdefault(self._plain(employee.code), employee)

    @staticmethod
    def _plain(code: str) -> str:
        return code.strip().lstrip("0")

    def find(self, code: Any) -> Employee | None:
        raw = text(code)
        return self.by_code.get(raw) or self.by_code.get(self._plain(raw))


def setup_name(db: Session, group: str, known: set[str]) -> str:
    """The payroll setup an employee group is paid under; a group without a setup gets one (named like the group)."""
    name = clean(group) or "Default"
    if name not in known:
        db.add(ListRecord(screen="catalog-payroll-setup", cells=[name], status="Active", created_by=ACTOR))
        known.add(name)
    return name


def known_setups(db: Session) -> set[str]:
    names = set()
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == "catalog-payroll-setup", ListRecord.is_deleted.is_(False))):
        if isinstance(row.cells, list) and row.cells:
            names.add(str(row.cells[0]))
    return names


# ---------------------------------------------------------------------------------------------------------------
# Payroll Summary

EARNING_COLUMNS = ["Bonus", "LeaveEncash", "Commisions", "Expense", "Overtime Amount", "Daily Wages", "Adjustments"]
EARNING_LABELS = {"Bonus": "Bonus", "LeaveEncash": "Leave Encashment", "Commisions": "Commission", "Expense": "Reimbursement", "Overtime Amount": "Overtime", "Daily Wages": "Daily Wages", "Adjustments": "Adjustments"}
DEDUCTION_LABELS = {
    "AbsentDeduction": "Absent Deduction", "CarDep": "Car Dep", "EOBI": "EOBI", "LWPDeduction": "LWP Deduction", "WorkFromHome": "Work From Home",
    "Deductions": "Deductions", "AbsenseDeduction": "Absence Deduction", "MissingDeduction": "Missing Attendance Deduction", "ShortTimeDeduction": "Short Time Deduction",
    "PreJoiningDeduction": "Pre Joining Date Deduction", "postLeavingDeduction": "Post Leaving Deduction", "AdvanceSalary": "Advance Salary", "Loans": "Loan",
    "PFLoans": "PF Loan", "EmployeePF": "Employee Provident Fund", "Gratuityloan": "Gratuity Loan", "NoticePeriod": "Notice Period", "Employeevps": "Voluntary Pension (Employee)",
    "Employeevpsarrears": "Voluntary Pension Arrears", "Employeepfarrears": "Provident Fund Arrears", "Processing Fee": "Processing Fee", "Tax": "Tax", "ExtraTax": "Extra Tax",
    "PenaltyAmount": "Penalty",
}
ARREARS = "Pre Increment Arrears"
MARK = ACTOR


def _approved(by: str = ACTOR) -> list[dict]:
    return [{"by": by, "status": "Approved", "at": datetime.now().strftime("%d-%b-%Y %I:%M %p"), "remark": "Loaded from the previous system's report"}]


def _slip(db: Session, employee: Employee, year: int, month: int) -> tuple[Payslip, bool]:
    row = db.scalar(select(Payslip).where(Payslip.employee_id == employee.id, Payslip.year == year, Payslip.month == month, Payslip.payslip_type == "Salary"))
    if row is not None:
        return row, False
    row = Payslip(employee_id=employee.id, year=year, month=month, payslip_type="Salary")
    db.add(row)
    return row, True


def import_payroll_summary(db: Session, rows: list[list], pending: bool = False) -> dict[str, int]:
    rows = grid(rows)
    start, col = columns(rows, "S#")
    header = [text(cell) for cell in rows[start]]
    cell = lambda row, name: row[col[name]] if name in col else None  # the optional amount columns may be left out
    people = Employees(db)
    setups = known_setups(db)
    salaries = {s.employee_id: s.payroll_setup for s in db.scalars(select(EmployeeSalary))}
    created = updated = skipped = unresolved = 0
    seen: set[tuple[int, int, int]] = set()
    for row in rows[start + 1:]:
        if not text(row[0]).isdigit():
            continue
        period = re.match(r"([A-Za-z]+)\s+(\d{4})", text(row[col["Salary Period"]]))
        employee = people.find(row[col["EmployeeCode"]])
        if not period or period.group(1) not in MONTHS:
            skipped += 1
            continue
        if employee is None:
            unresolved += 1
            continue
        year, month = int(period.group(2)), MONTHS[period.group(1)]
        if (employee.id, year, month) in seen:
            skipped += 1
            continue
        seen.add((employee.id, year, month))
        slip, is_new = _slip(db, employee, year, month)
        if not is_new and slip.created_by != ACTOR:
            skipped += 1  # a payslip made by a payroll run is never replaced
            continue
        gross = amount(row[col["TotalAllowances"]])
        net = amount(row[col["Total"]])
        additions = [[EARNING_LABELS[name], str(amount(row[col[name]]))] for name in EARNING_COLUMNS if name in col and amount(row[col[name]])]
        tax = amount(cell(row, "IncomeTax"))
        deductions = [[label, str(amount(row[col[name]]))] for name, label in DEDUCTION_LABELS.items() if name in col and amount(row[col[name]])]
        owed_adds = sum((amount(a) for _, a in additions), ZERO)
        owed_deds = sum((amount(a) for _, a in deductions), ZERO)
        gap = gross + owed_adds - owed_deds - tax - net
        if gap < 0:
            additions.append([ARREARS, str(-gap)])  # the report pays more than its columns explain: arrears of an increment
        elif gap > 0:
            deductions.append(["Other Deductions", str(gap)])
        slip.payroll_setup = salaries.get(employee.id) or setup_name(db, employee.employee_group, setups)
        slip.payslip_period = "Monthly Payslip"
        slip.gross = gross
        slip.additions = sum((amount(a) for _, a in additions), ZERO)
        slip.deductions = sum((amount(a) for _, a in deductions), ZERO)
        slip.tax, slip.net = tax, net
        slip.lines = {"earnings": [["Total Allowances", str(gross)]], "additions": additions, "deductions": deductions, "employer": [], "attendance": (slip.lines or {}).get("attendance", {}),
                      **({"monthly_salary": slip.lines["monthly_salary"]} if (slip.lines or {}).get("monthly_salary") else {}),
                      "loan": {"balance": str(amount(cell(row, "Loan Balance"))), "installment": str(amount(cell(row, "Loan Installment"))), "requested": str(amount(cell(row, "Requested Loan")))}}
        # Loaded as history (approved and paid), or as pending payslips that still go through payslip approval.
        slip.status, slip.disbursed, slip.held, slip.approvals = ("Pending", False, False, []) if pending else ("Approved", True, False, _approved())
        slip.created_by = slip.modified_by = ACTOR
        created += is_new
        updated += not is_new
    db.flush()
    return {"payslips created": created, "payslips refreshed": updated, "rows skipped": skipped, "rows without an employee record": unresolved, "months": len({(y, m) for _, y, m in seen})}


# ---------------------------------------------------------------------------------------------------------------
# Salary Sheet

def import_salary_sheet(db: Session, rows: list[list]) -> dict[str, int]:
    rows = grid(rows)
    period = title_month(rows)
    if period is None:
        raise ValueError("Could not read the salary month")
    year, month = period
    start, col = columns(rows, "Employee Code")
    people = Employees(db)
    setups = known_setups(db)
    salaries = {s.employee_id: s for s in db.scalars(select(EmployeeSalary))}
    new_salaries = updated_salaries = enriched = new_slips = unresolved = 0
    for row in rows[start + 1:]:
        if not text(row[0]).isdigit():
            continue
        employee = people.find(row[col["Employee Code"]])
        if employee is None:
            unresolved += 1
            continue
        monthly = amount(row[col["Monthly Salary"]])
        method = clean(row[col["Payment Method"]])
        details = {
            "paymentMethod": method, "employerBank": clean(row[col["Employer Bank"]]), "bank": employee_bank(clean(row[col["Employee Bank"]])),
            "accountTitle": clean(row[col["Account Title"]]), "accountNo": clean(row[col["Account No"]]), "asOf": f"{year}-{month:02d}",
        }
        salary = salaries.get(employee.id)
        if salary is None:
            salary = EmployeeSalary(employee_id=employee.id, payroll_setup=setup_name(db, employee.employee_group, setups), salary_type="Monthly Salary", monthly_gross=monthly,
                                    details=details, modified_by=ACTOR)
            db.add(salary)
            salaries[employee.id] = salary
            new_salaries += 1
        else:
            salary.monthly_gross, salary.details, salary.modified_by = monthly, {**(salary.details or {}), **details}, ACTOR
            updated_salaries += 1
        profile = dict(employee.profile or {})
        for key, value in (("AccountNo", details["accountNo"]), ("AccountTitle", details["accountTitle"]), ("Bank", details["bank"])):
            if value and value not in ("-", "--"):
                profile[key] = value
        employee.profile = profile

        slip, is_new = _slip(db, employee, year, month)
        if not is_new and slip.created_by != ACTOR:
            continue
        earned, other = amount(row[col["Earned Basic"]]), amount(row[col["Other Allowance"]])
        lines = dict(slip.lines or {})
        lines["earnings"] = [["Basic Salary", str(earned)], *([["Other Allowance", str(other)]] if other else [])]
        lines["monthly_salary"] = str(monthly)
        lines["attendance"] = {
            "paid_days": str(amount(row[col["Attendance Days"]])), "worked_hours": str(amount(row[col["Total Worked Hours"]])), "short_time": str(amount(row[col["Total Short Time"]])),
            "overtime_hours": str(amount(row[col["OT Hours"]])), "variance": str(amount(row[col["Monthly Variance"]])),
        }
        if is_new:
            loan, other_ded = amount(row[col["Loan"]]), amount(row[col["Other Deduction"]])
            lines.update(additions=[["Overtime", str(amount(row[col["OT Amount"]]))]] if amount(row[col["OT Amount"]]) else [], employer=[],
                         deductions=[[label, str(value)] for label, value in (("Loan", loan), ("Other Deduction", other_ded)) if value])
            slip.payroll_setup, slip.payslip_period = salary.payroll_setup, "Monthly Payslip"
            slip.gross, slip.additions, slip.deductions, slip.tax = amount(row[col["Gross Pay"]]), amount(row[col["OT Amount"]]), loan + other_ded, ZERO
            slip.net = amount(row[col["Net Pay"]])
            slip.status, slip.disbursed, slip.approvals, slip.created_by = "Approved", True, _approved(), ACTOR
            new_slips += 1
        slip.lines, slip.modified_by = lines, ACTOR
        enriched += not is_new
    db.flush()
    return {"salaries created": new_salaries, "salaries refreshed": updated_salaries, "payslips enriched with attendance": enriched, "payslips created": new_slips, "rows without an employee record": unresolved}


# ---------------------------------------------------------------------------------------------------------------
# Salary Change

SALARY_SCREEN = "req:salary-changes"


def import_salary_change(db: Session, rows: list[list]) -> dict[str, int]:
    rows = grid(rows)
    start, col = columns(rows, "Sr#")
    people = Employees(db)
    setups = known_setups(db)
    existing = set()
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == SALARY_SCREEN, ListRecord.is_deleted.is_(False))):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        values = data.get("values") or {}
        existing.add((str(data.get("employeeId")), str(values.get("Date")), str(values.get("AmountType")), str(values.get("Amount"))))
    latest: dict[int, tuple[date, Decimal]] = {}
    created = duplicates = unresolved = 0
    stamp = datetime.now().strftime("%d-%b-%Y %I:%M %p")
    for row in rows[start + 1:]:
        if not text(row[0]).isdigit():
            continue
        employee = people.find(row[col["Employee Code"]])
        effective = day_of(row[col["Effective Date"]])
        if employee is None or effective is None:
            unresolved += 1
            continue
        up = text(row[col["Salary Change Type"]]).lower().startswith("incr")
        change = amount(row[col["Incremented Amount" if up else "Decremented Amount"]])
        after = amount(row[col["Salary After Change"]])
        if effective >= latest.get(employee.id, (date.min, ZERO))[0]:
            latest[employee.id] = (effective, after)
        key = (str(employee.id), effective.isoformat(), "Incremented" if up else "Decremented", str(change))
        if key in existing:
            duplicates += 1
            continue
        existing.add(key)
        narration = clean(row[col["Narration"]])
        values = {"Title": narration or ("Increment" if up else "Decrement"), "Date": effective.isoformat(), "ChangeType": "Amount", "AmountType": key[2], "Amount": str(change),
                  "Description": narration, "PreviousSalary": str(amount(row[col["Previous Salary"]])), "NewSalary": str(after)}
        data = {"employeeId": str(employee.id), **request_who.describe(employee), "values": values, "status": "Approved", "approvals": _approved(), "level": 0, "route": [], "requesterId": None,
                "addedBy": ACTOR, "addedOn": stamp, "applied": True, "legacy": "salary-change"}
        db.add(ListRecord(screen=SALARY_SCREEN, cells=[data], status="Approved", created_by=ACTOR))
        created += 1
    # The latest change is the salary now, unless a newer salary sheet already holds it.
    salaries = {s.employee_id: s for s in db.scalars(select(EmployeeSalary))}
    set_salary = new_salary = 0
    for employee_id, (effective, after) in latest.items():
        salary = salaries.get(employee_id)
        employee = db.get(Employee, employee_id)
        if salary is None:
            db.add(EmployeeSalary(employee_id=employee_id, payroll_setup=setup_name(db, employee.employee_group if employee else "", setups), salary_type="Monthly Salary", monthly_gross=after,
                                  details={"asOf": effective.strftime("%Y-%m")}, modified_by=ACTOR))
            new_salary += 1
            continue
        as_of = str((salary.details or {}).get("asOf") or "")
        if not as_of or effective.strftime("%Y-%m") > as_of:
            salary.monthly_gross, salary.modified_by = after, ACTOR
            salary.details = {**(salary.details or {}), "asOf": effective.strftime("%Y-%m")}
            set_salary += 1
    db.flush()
    return {"salary changes created": created, "already loaded": duplicates, "rows without an employee record": unresolved,
            "salaries updated to the latest change": set_salary, "salaries created from the latest change": new_salary}


# ---------------------------------------------------------------------------------------------------------------
# Attendance Detail

SHIFT_SCREEN = att.SHIFT_SCREEN
SOURCE = "attendance-detail"
BATCH_NAME = "Attendance Detail import"
LEGACY_EARLY_GRACE = 15


def shift_label(name: str) -> str:
    label = re.sub(r"\s+", " ", name.strip())
    return att.OFF if label.upper().startswith("OFF") else label


def ensure_shifts(db: Session, wanted: dict[str, tuple[str, str]]) -> int:
    """Adds the shifts the report uses that the Shift Plan does not have yet."""
    have = {str(row.cells[0]) for row in db.scalars(select(ListRecord).where(ListRecord.screen == SHIFT_SCREEN, ListRecord.is_deleted.is_(False))) if isinstance(row.cells, list) and row.cells}
    added = 0
    for name, (begin, end) in sorted(wanted.items()):
        if name in have or name == att.OFF or not begin or not end:
            continue
        overnight = "Yes" if end <= begin else "No"
        db.add(ListRecord(screen=SHIFT_SCREEN, cells=[name, name, begin, end, "", "", "No", overnight, "No", "", "", "", ""], status="Active", created_by=ACTOR))
        added += 1
    return added


RANGE = re.compile(r"^(\d{1,2}):(\d{2})\s*([AP]M)\s*-\s*(\d{1,2}):(\d{2})\s*([AP]M)$", re.IGNORECASE)


def _clock24(hour: str, minute: str, meridiem: str) -> str:
    return f"{int(hour) % 12 + (12 if meridiem.upper() == 'PM' else 0):02d}:{minute}"


def schedule_range(name: str) -> tuple[str, str] | None:
    """('21:00', '06:00') for a schedule named after its hours, like "09:00 PM - 06:00 AM"."""
    found = RANGE.match(name.strip())
    return (_clock24(*found.group(1, 2, 3)), _clock24(*found.group(4, 5, 6))) if found else None


def _close(a: str, b: str) -> bool:
    gap = abs(att._minutes(a) - att._minutes(b))
    return min(gap, 1440 - gap) <= 2


def shifts_for_schedules(db: Session, names: set[str]) -> dict[str, str]:
    """The shift each schedule name stands for: a schedule named after its hours is that shift (an existing shift with the same hours, else a new one named like the schedule)."""
    have = att.shifts(db)
    found: dict[str, str] = {}
    for name in sorted(names):
        if name in have:
            found[name] = name
            continue
        hours = schedule_range(name)
        if not hours:
            continue
        match = next((shift.name for shift in have.values() if _close(shift.start, hours[0]) and _close(shift.end, hours[1])), None)
        if match is None:
            ensure_shifts(db, {name: hours})
            have[name] = att.Shift(name, hours[0], hours[1], hours[1] <= hours[0])
            match = name
        found[name] = match
    return found


def ensure_month_schedule(db: Session, name: str, year: int, month: int, shift: str, actor: str = ACTOR) -> bool:
    """A schedule named after its shift: that shift on weekdays and OFF on Saturday and Sunday. Left alone when the month already has it."""
    if db.scalar(select(ScheduleTemplate).where(ScheduleTemplate.name == name, ScheduleTemplate.year == year, ScheduleTemplate.month == month)):
        return False
    db.add(ScheduleTemplate(name=name, year=year, month=month, days=month_days(year, month, shift), created_by=actor))
    return True


def month_days(year: int, month: int, shift: str) -> dict[str, str]:
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return {str(day): (att.OFF if date(year, month, day).weekday() >= 5 else shift) for day in range(1, last + 1)}


def fill_missing_schedule_days(db: Session, actor: str = "Schedule repair") -> list[dict[str, Any]]:
    """Fill every blank day on a schedule template so Amend Attendance and the engines see the whole month.

    Weekdays get the template's usual shift (the most common non-OFF day already set); Saturday and Sunday get OFF.
    Days that already have a shift or OFF are left alone. Templates with no shift on any day are skipped.
    """
    from sqlalchemy.orm.attributes import flag_modified

    changed: list[dict[str, Any]] = []
    for template in db.scalars(select(ScheduleTemplate).order_by(ScheduleTemplate.year, ScheduleTemplate.month, ScheduleTemplate.name)):
        days = {str(key): str(value).strip() for key, value in (template.days or {}).items() if str(value).strip()}
        last = (date(template.year + (template.month == 12), template.month % 12 + 1, 1) - timedelta(days=1)).day
        usual = Counter(shift for shift in days.values() if shift != att.OFF).most_common(1)
        if not usual:
            continue
        shift = usual[0][0]
        added: list[str] = []
        for day in range(1, last + 1):
            key = str(day)
            if key in days:
                continue
            fill = att.OFF if date(template.year, template.month, day).weekday() >= 5 else shift
            days[key] = fill
            added.append(f"{key}:{fill}")
        if not added:
            continue
        template.days = days
        flag_modified(template, "days")
        template.modified_by = actor
        changed.append({"id": template.id, "name": template.name, "year": template.year, "month": template.month, "filled": len(added), "shift": shift})
    return changed


def fix_weekday_off_days(db: Session, actor: str = "Schedule repair") -> list[dict[str, Any]]:
    """Replace OFF on Monday–Friday with the template's usual shift.

    Hand-copied months often marked Tue/Wed as OFF because those day numbers were weekends in the source month.
    Weekdays are working days here; Saturday and Sunday stay OFF. Templates with no working shift are skipped.
    Per-day shift overrides are not changed.
    """
    from sqlalchemy.orm.attributes import flag_modified

    changed: list[dict[str, Any]] = []
    for template in db.scalars(select(ScheduleTemplate).order_by(ScheduleTemplate.year, ScheduleTemplate.month, ScheduleTemplate.name)):
        days = {str(key): str(value).strip() for key, value in (template.days or {}).items() if str(value).strip()}
        usual = Counter(shift for shift in days.values() if shift != att.OFF).most_common(1)
        if not usual:
            continue
        shift = usual[0][0]
        fixed: list[str] = []
        for key, value in list(days.items()):
            if value != att.OFF:
                continue
            try:
                day = date(template.year, template.month, int(key))
            except (TypeError, ValueError):
                continue
            if day.weekday() >= 5:
                continue
            days[key] = shift
            fixed.append(key)
        if not fixed:
            continue
        template.days = days
        flag_modified(template, "days")
        template.modified_by = actor
        changed.append({
            "id": template.id, "name": template.name, "year": template.year, "month": template.month,
            "fixed": len(fixed), "days": fixed, "shift": shift,
        })
    return changed


def rebuild_attendance_from_device_punches(db: Session, start: date, end: date, actor: str = "Schedule repair") -> dict[str, Any]:
    """Re-group stored device punches into attendance days for ``start``…``end`` (after schedules change)."""
    from app.models import DevicePunch
    from app.services import punches as punch_service

    low = datetime.combine(start - timedelta(days=1), datetime.min.time())
    high = datetime.combine(end + timedelta(days=2), datetime.max.time().replace(microsecond=0))
    rows = list(db.execute(
        select(DevicePunch.punch_code, DevicePunch.punched_at, DevicePunch.state)
        .where(DevicePunch.punched_at >= low, DevicePunch.punched_at <= high)
        .order_by(DevicePunch.punched_at)
    ).all())
    if not rows:
        return {"days_saved": 0, "employees": 0, "raw": 0, "from": None, "to": None}
    batch = [(code, stamped, state or "") for code, stamped, state in rows]
    result = punch_service.ingest(db, batch, by=actor)
    ids = result.get("ids") or []
    if ids:
        att.refresh_status(db, ids, start, end)
    return {
        "days_saved": result.get("days_saved", 0),
        "employees": result.get("employees", 0),
        "raw": len(batch),
        "from": result.get("from"),
        "to": result.get("to"),
    }


SHORT_RANGE = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*([ap]m)\s*(?:to|-)\s*(\d{1,2})(?::(\d{2}))?\s*([ap]m)$", re.IGNORECASE)


def _label(clock: str) -> str:
    hour, minute = int(clock[:2]), clock[3:]
    return f"{(hour % 12) or 12:02d}:{minute} {'PM' if hour >= 12 else 'AM'}"


def short_schedule(text_: str) -> str | None:
    """"8pm to 5am" as the schedule name the Work Schedule uses: "08:00 PM - 05:00 AM"."""
    found = SHORT_RANGE.match(text_.strip())
    if not found:
        return None
    begin = _clock24(found.group(1), found.group(2) or "00", found.group(3))
    end = _clock24(found.group(4), found.group(5) or "00", found.group(6))
    return f"{_label(begin)} - {_label(end)}"


def import_shift_list(db: Session, rows: list[list]) -> dict[str, int]:
    """A list of employees and the shift each works ("Inoviotech Schedules": Code, EmployeeName, Station, Department, Shifts). It has no month, so it becomes the
    schedule of the current one; the shift is added to the Shift Plan when it is new, the month gets a schedule of that name, and the employee is assigned to it."""
    start = header_at(rows, "Shifts")
    header = [text(cell) for cell in rows[start]]
    col = {name: header.index(name) for name in header if name}
    people = Employees(db)
    today = date.today()
    parsed: list[tuple[Employee, str, list]] = []
    skipped = unresolved = 0
    for row in rows[start + 1:]:
        if not text(row[col["Code"]]):
            continue
        employee = people.find(row[col["Code"]])
        if employee is None:
            unresolved += 1
            continue
        name = short_schedule(text(row[col["Shifts"]]))
        if name is None:
            skipped += 1  # "wfh", "-" or empty: no hours to plan
            continue
        parsed.append((employee, name, row))
    shift_of = shifts_for_schedules(db, {name for _e, name, _r in parsed})
    created = sum(ensure_month_schedule(db, name, today.year, today.month, shift_of[name], "Shift list import") for name in sorted({name for _e, name, _r in parsed}))
    source = f"work-schedule:{today.year}-{today.month:02d}"
    ids = [employee.id for employee, _n, _r in parsed]
    for chunk in range(0, len(ids), 500):
        db.execute(delete(WorkSchedule).where(WorkSchedule.employee_id.in_(ids[chunk:chunk + 500]), WorkSchedule.year == today.year, WorkSchedule.month == today.month))
    for employee, name, row in parsed:
        db.add(WorkSchedule(
            employee_code=employee.code, employee_id=employee.id, employee_name=employee.name, station=employee.station or text(row[col["Station"]]),
            department=text(row[col["Department"]]), employee_group=employee.employee_group, designation=employee.designation,
            source=source, schedule_name=name, month=today.month, year=today.year,
        ))
    return {"employees scheduled": len(parsed), "schedules added": created, "shifts matched": len(shift_of), "rows without hours": skipped, "employees not found": unresolved}


def import_attendance_detail(db: Session, rows: list[list]) -> dict[str, int]:
    rows = grid(rows)
    start, col = columns(rows, "S#")
    people = Employees(db)
    plan: dict[int, dict[date, str]] = defaultdict(dict)
    punches: dict[tuple[int, date], tuple[date | None, str, date | None, str, str]] = {}
    leave_days: dict[int, dict[date, str]] = defaultdict(dict)
    times: dict[str, tuple[str, str]] = {}
    remarks: dict[tuple[int, date], str] = {}
    unresolved = 0
    for row in rows[start + 1:]:
        if not text(row[col["E.Code"]]) or not day_of(row[col["Schedule Date IN"]]):
            continue
        employee = people.find(row[col["E.Code"]])
        if employee is None:
            unresolved += 1
            continue
        day = day_of(row[col["Schedule Date IN"]])
        shift = shift_label(text(row[col["Shift"]]))
        remark = text(row[col["Remarks"]])
        plan[employee.id][day] = shift
        remarks[(employee.id, day)] = remark
        if shift != att.OFF:
            times.setdefault(shift, (clock(row[col["Schedule Time IN"]]), clock(row[col["Schedule Time OUT"]])))
        date_in, time_in = day_of(row[col["Actual Date IN"]]), clock(row[col["Actual Time IN"]])
        date_out, time_out = day_of(row[col["Actual Date OUT"]]), clock(row[col["Actual Time OUT"]])
        if time_in or time_out:
            punches[(employee.id, day)] = (date_in if time_in else None, time_in, date_out if time_out else None, time_out, remark)
        leave = re.search(r"On Leave\(([^)]+)\)", remark)
        if leave and not (time_in or time_out):
            leave_days[employee.id][day] = leave.group(1)
    if not plan:
        raise ValueError("No attendance rows found")

    added_shifts = ensure_shifts(db, times)
    months = sorted({(day.year, day.month) for days in plan.values() for day in days})

    # Day-by-day shifts: one schedule template per distinct pattern of a month, and every employee on theirs.
    for year, month in months:
        db.execute(delete(ScheduleTemplate).where(ScheduleTemplate.year == year, ScheduleTemplate.month == month, ScheduleTemplate.created_by == BATCH_NAME))
    db.flush()
    taken_names = {(t.name, t.year, t.month) for t in db.scalars(select(ScheduleTemplate))}
    assigned = templates = 0
    for year, month in months:
        patterns: dict[tuple, list[int]] = defaultdict(list)
        for employee_id, days in plan.items():
            mine = tuple(sorted((d.day, s) for d, s in days.items() if (d.year, d.month) == (year, month)))
            if mine:
                patterns[mine].append(employee_id)
        counter: Counter = Counter()
        for pattern, members in sorted(patterns.items(), key=lambda item: -len(item[1])):
            main = Counter(shift for _, shift in pattern if shift != att.OFF).most_common(1)
            base = main[0][0] if main else att.OFF
            counter[base] += 1
            name = f"{base} - {counter[base]}"[:120]
            while (name, year, month) in taken_names:
                counter[base] += 1
                name = f"{base} - {counter[base]}"[:120]
            taken_names.add((name, year, month))
            db.add(ScheduleTemplate(name=name, year=year, month=month, days={str(day): shift for day, shift in pattern}, created_by=BATCH_NAME, modified_by=BATCH_NAME))
            templates += 1
            for employee_id in members:
                employee = db.get(Employee, employee_id)
                db.execute(delete(WorkSchedule).where(WorkSchedule.employee_id == employee_id, WorkSchedule.year == year, WorkSchedule.month == month))
                db.add(WorkSchedule(employee_code=employee.code, employee_id=employee_id, employee_name=employee.name, station=employee.station,
                                    department=employee.department.name if employee.department else "", employee_group=employee.employee_group, designation=employee.designation,
                                    source=f"{SOURCE}:{year}-{month:02d}", schedule_name=name, month=month, year=year))
                assigned += 1

    # Approved leave days become approved leave requests (one per run of consecutive days of one type).
    for year, month in months:
        for row in db.scalars(select(ListRecord).where(ListRecord.screen == leave_service.LEAVE_SCREEN)):
            data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
            if data.get("legacy") == f"{SOURCE}:{year}-{month:02d}":
                db.delete(row)
    stamp = datetime.now().strftime("%d-%b-%Y %I:%M %p")
    leaves = 0
    for employee_id, days in leave_days.items():
        run: list[date] = []
        kind = ""
        for day in sorted(days) + [date.max]:
            if run and (day != run[-1] + timedelta(days=1) or days.get(day) != kind):
                values = {"LeaveType": kind, "FromDate": run[0].isoformat(), "ToDate": run[-1].isoformat(), "Duration": "Full Day", "Days": str(len(run)), "Reason": "Loaded from Attendance Detail"}
                who = db.get(Employee, employee_id)
                data = {"employeeId": str(employee_id), **(request_who.describe(who) if who else {}), "values": values, "status": "Approved", "approvals": _approved(), "level": 0, "route": [], "requesterId": None,
                        "addedBy": ACTOR, "addedOn": stamp, "legacy": f"{SOURCE}:{run[0].year}-{run[0].month:02d}"}
                db.add(ListRecord(screen=leave_service.LEAVE_SCREEN, cells=[data], status="Approved", created_by=ACTOR))
                leaves += 1
                run = []
            if day != date.max:
                if not run:
                    kind = days[day]
                run.append(day)

    # Punches. A day somebody corrected by hand (an amended day or an approved request) is left as it is.
    keep = 0
    existing = {(r.employee_id, r.day): r for r in db.scalars(select(AttendanceDay).where(AttendanceDay.day >= min(d for (_, d) in punches), AttendanceDay.day <= max(d for (_, d) in punches)))} if punches else {}
    saved = 0
    for (employee_id, day), (date_in, time_in, date_out, time_out, _remark) in punches.items():
        row = existing.get((employee_id, day))
        if row is not None and row.source in ("amend", "request"):
            keep += 1
            continue
        if row is None:
            row = AttendanceDay(employee_id=employee_id, day=day)
            db.add(row)
        if date_in and date_out and time_in and time_out and date_out <= date_in and time_out < time_in:
            date_out = date_in + timedelta(days=1)  # in at 09:30 PM, out at 06:29 AM: the out is the next morning even where the report repeats the in date
        row.date_in, row.time_in, row.date_out, row.time_out = date_in, time_in, date_out, time_out
        row.source, row.modified_by = "upload", ACTOR
        saved += 1
    # The report only marks an early departure from 15 minutes before the shift ends, so the settings get the same early-leaving grace (unless one was saved).
    early = db.scalar(select(SettingValue).where(SettingValue.screen == att.RULES_SCREEN, SettingValue.field == "earlyGraceMinutes"))
    if early is None:
        db.add(SettingValue(screen=att.RULES_SCREEN, field="earlyGraceMinutes", value=str(LEGACY_EARLY_GRACE)))
    db.flush()
    ids = sorted(plan)
    first, last = min(d for days in plan.values() for d in days), max(d for days in plan.values() for d in days)
    att.refresh_status(db, ids, first, last)
    db.flush()
    return {"attendance days saved": saved, "days kept (corrected by hand)": keep, "employees": len(ids), "schedule templates": templates, "employees put on a schedule": assigned,
            "shifts added to the Shift Plan": added_shifts, "leave requests created": leaves, "rows without an employee record": unresolved,
            "early-leaving grace (minutes)": int(att.grace_minutes(db)[1]), "days where the system status differs from the report": _disagreements(db, plan, remarks, first, last)}


def _expected(remark: str) -> str:
    """What the report called the day: present, leave, absent or holiday ("" when it says something the system cannot check)."""
    lowered = remark.lower()
    if lowered.startswith("present"):
        return "present"
    if lowered.startswith("on leave"):
        return "leave"
    if lowered.startswith("absent"):
        return "absent"
    if lowered == "holiday":
        return "holiday"
    return ""


def _disagreements(db: Session, plan: dict[int, dict[date, str]], remarks: dict[tuple[int, date], str], first: date, last: date) -> int:
    """How many days the system would call something else than the report did (present / absent / leave / holiday)."""
    ids = sorted(plan)
    table, holidays, today = att.shifts(db), leave_service.holidays(db), date.today()
    plans, taken = att.plan(db, ids, first, last), att.leaves(db, ids, first, last)
    punched = att.punches(db, ids, first, last)
    stations = {row[0]: row[1] for row in db.execute(select(Employee.id, Employee.station).where(Employee.id.in_(ids)))}
    different = 0
    for (employee_id, day), remark in remarks.items():
        expected = _expected(remark)
        if not expected:
            continue
        result = att.evaluate(day, plans.get((employee_id, day)), punched.get((employee_id, day)), holidays, taken.get((employee_id, day)), table, today, stations.get(employee_id, ""))
        got = {"Present": "present", "Missing Attendance": "present", "Absent": "absent", "Leave": "leave", "Half Day Leave": "leave", "Quarter Day Leave": "leave"}.get(result.status)
        if got is None and "Holiday" in result.status:
            got = "holiday" if expected == "holiday" else "present"
        different += got != expected
    return different


# ---------------------------------------------------------------------------------------------------------------
# Payroll Comparison (read only)

def import_payroll_comparison(db: Session, rows: list[list]) -> dict[str, Any]:
    """Checks the report's summary against the payslips in the system; nothing is written."""
    rows = grid(rows)
    start = header_at(rows, "S#")
    header = [text(cell) for cell in rows[start]]
    periods = []
    for label in header[2:]:
        found = re.match(r"([A-Za-z]+)-(\d{4})$", label)
        if found and found.group(1) in MONTHS:
            periods.append((int(found.group(2)), MONTHS[found.group(1)], header.index(label)))
    if not periods:
        raise ValueError("Could not read the months")
    wanted = {"Allowance/Basic": "gross", "Deduction": "deduction"}
    summary: dict[str, list[Decimal]] = {}
    count: list[Decimal] = []
    for row in rows[start + 1:start + 12]:
        title = text(row[1])
        if title in wanted:
            summary[wanted[title]] = [amount(row[index]) for _, _, index in periods]
    for row in rows:
        if text(row[1]) == "No Of PaySlip":
            count = [amount(row[index]) for _, _, index in periods]
    result: dict[str, Any] = {}
    for position, (year, month, _) in enumerate(periods):
        slips = list(db.scalars(select(Payslip).where(Payslip.year == year, Payslip.month == month, Payslip.status != "Rejected")))
        label = f"{MONTH_NAMES[month - 1]} {year}"
        gross = sum((s.gross + s.additions for s in slips), ZERO)
        deduction = sum((s.deductions + s.tax for s in slips), ZERO)
        result[f"{label}: payslips in the system / in the report"] = f"{len(slips)} / {int(count[position]) if position < len(count) else '-'}"
        if "gross" in summary:
            result[f"{label}: earnings in the system / in the report"] = f"{gross:,.0f} / {summary['gross'][position]:,.0f}"
        if "deduction" in summary:
            result[f"{label}: deductions in the system / in the report"] = f"{deduction:,.0f} / {summary['deduction'][position]:,.0f}"
    return result


# ---------------------------------------------------------------------------------------------------------------
# Payroll Summary, final disbursement version (bank details, processing entity and the date the payment was processed)

def import_payroll_disbursement(db: Session, rows: list[list]) -> dict[str, Any]:
    """The month's payroll as it was paid: marks the payslips disbursed, keeps who processed each payment (entity, date) and loads the employees' bank details."""
    rows = grid(rows)
    start, col = columns(rows, "S#")
    for needed in ("Salary Period", "EmployeeCode", "Net Salary", "Processing Entity"):
        if needed not in col:
            raise ValueError(f"The workbook has no {needed} column.")
    people = Employees(db)
    salaries = {s.employee_id: s for s in db.scalars(select(EmployeeSalary))}
    cell = lambda row, name: row[col[name]] if name in col else None  # noqa: E731
    created = marked = held = unresolved = no_slip = net_differs = bank_saved = 0
    differs: list[str] = []
    for row in rows[start + 1:]:
        if not text(row[0]).isdigit():
            continue
        period = re.match(r"([A-Za-z]+)\s+(\d{4})", text(cell(row, "Salary Period")))
        employee = people.find(cell(row, "EmployeeCode"))
        if not period or period.group(1) not in MONTHS:
            continue
        if employee is None:
            unresolved += 1
            continue
        year, month = int(period.group(2)), MONTHS[period.group(1)]
        net = amount(cell(row, "Net Salary"))
        slip, is_new = _slip(db, employee, year, month)
        if is_new:
            gross = amount(cell(row, "TotalEarnings"))
            deductions = [[label, str(amount(cell(row, name)))] for name, label in (("CarDep", "Car Dep"), ("Deductions", "Other Deductions"), ("AbsenseDeduction", "Absent Deduction"), ("MissingDeduction", "Missing Attendance Deduction"),
                                                                                      ("PreJoiningDeduction", "Pre Joining Deduction"), ("Loans", "Loan Installment")) if amount(cell(row, name))]
            tax = amount(cell(row, "IncomeTax")) + amount(cell(row, "Tax"))
            slip.payroll_setup = salaries[employee.id].payroll_setup if employee.id in salaries else ""
            slip.payslip_period, slip.status, slip.created_by = "Monthly Payslip", "Approved", ACTOR
            slip.gross, slip.additions, slip.tax, slip.net = gross, ZERO, tax, net
            slip.deductions = sum((amount(a) for _, a in deductions), ZERO)
            slip.lines = {"earnings": [["Total Allowances", str(gross)]], "additions": [], "deductions": deductions, "employer": [], "attendance": {}}
            slip.approvals = _approved()
            created += 1
        elif abs(slip.net - net) > Decimal("1"):
            net_differs += 1
            differs.append(f"{employee.code} {employee.name}: {slip.net:,.0f} in the system, {net:,.0f} in the file")
        status = text(row[col["Processing Entity"] + 1]) if col["Processing Entity"] + 1 < len(row) else ""
        bank_label = text(cell(row, "Employee Bank Name"))
        on_hold = "hold" in bank_label.lower()
        done = re.search(r"processed on\s+(\d{1,2})\.(\d{1,2})\.(\d{4})", status, re.I)
        details = dict(slip.lines or {})
        details["disbursement"] = {"entity": text(cell(row, "Processing Entity")), "status": status or ("On hold" if on_hold else "Not processed"), "method": text(cell(row, "PaymentMethod")).replace("--", ""),
                                   "date": date(int(done.group(3)), int(done.group(2)), int(done.group(1))).isoformat() if done else ""}
        slip.lines = details
        if on_hold:
            slip.held, slip.disbursed = True, False
            held += 1
        elif done:
            slip.disbursed = True
            marked += 1
        # bank details: what the employee already has is kept, blanks are filled
        salary = salaries.get(employee.id)
        if salary is not None:
            have = dict(salary.details or {})
            wanted = {"bank": employee_bank(re.sub(r"\s*\(hold\)", "", bank_label, flags=re.I).strip()), "branchCode": text(cell(row, "Employee Branch Code")), "accountNo": text(cell(row, "Employee Ac #")),
                      "accountTitle": text(cell(row, "Employee Ac Title")), "employerBank": text(cell(row, "Employer Bank Name")), "employerBranch": text(cell(row, "Employer Branch Name")),
                      "employerAccountNo": text(cell(row, "Employer Ac #")), "employerTitle": text(cell(row, "Employer Ac Title")), "paymentMethod": text(cell(row, "PaymentMethod")),
                      "processingEntity": text(cell(row, "Processing Entity"))}
            entity = text(cell(row, "Processing Entity"))
            if entity and not str((employee.profile or {}).get(entity_service.PROFILE_KEY) or "").strip():
                employee.profile = {**(employee.profile or {}), entity_service.PROFILE_KEY: entity}
            changed = False
            for key, value in wanted.items():
                if value and value not in ("-", "--") and not have.get(key):
                    have[key], changed = value, True
            if changed:
                salary.details = have
                bank_saved += 1
    db.flush()
    return {"payslips created": created, "payslips marked as disbursed": marked, "payslips on hold": held, "employees with bank details added": bank_saved, "rows without an employee record": unresolved,
            "net salary differs from the system": net_differs, **({"differences": differs[:10]} if differs else {})}


# ---------------------------------------------------------------------------------------------------------------
# Employer bank details: the company accounts salaries are paid from, kept once in Organization > Constant > Bank Branch

EMPLOYER_COLUMNS = ("Employer Bank Name", "Employer Branch Name", "Employer Ac #", "Employer Ac Title")


def import_employer_banks(db: Session, rows: list[list]) -> dict[str, int]:
    """A workbook with the columns Employer Bank Name, Employer Branch Name, Employer Ac # and Employer Ac Title: one Bank Branch row per account number. An account that is
    already there gets the branch name and account title of the workbook (its city and branch no stay); a new one is added. Repeating the import changes nothing more."""
    rows = grid(rows)
    start, col = columns(rows, "Employer Ac #")
    for needed in EMPLOYER_COLUMNS:
        if needed not in col:
            raise ValueError(f"The workbook has no {needed} column.")
    from app.services import employer_banks

    banks = {employer_banks.short_bank(str(row.cells[0])): str(row.cells[0]).strip() for row in db.scalars(select(ListRecord).where(ListRecord.screen == "constant-employer-bank", ListRecord.is_deleted.is_(False))) if row.cells}
    existing = {str(row.cells[4]).strip(): row for row in db.scalars(select(ListRecord).where(ListRecord.screen == employer_banks.SCREEN, ListRecord.is_deleted.is_(False))) if row.cells and len(row.cells) > 4}
    added = updated = unchanged = 0
    for row in rows[start + 1:]:
        number = text(row[col["Employer Ac #"]])
        if not number:
            continue
        bank = text(row[col["Employer Bank Name"]])
        wanted = [banks.get(employer_banks.short_bank(bank), bank), "", text(row[col["Employer Branch Name"]]), "", number, text(row[col["Employer Ac Title"]])]
        found = existing.get(number)
        if found is None:
            created = ListRecord(screen=employer_banks.SCREEN, cells=wanted, status="")
            db.add(created)
            existing[number] = created
            added += 1
            continue
        cells = [*(found.cells or []), "", "", "", "", "", ""][:6]
        after = [wanted[0] or cells[0], cells[1], wanted[2] or cells[2], cells[3], number, wanted[5] or cells[5]]
        if after != cells:
            found.cells = after
            updated += 1
        else:
            unchanged += 1
    db.flush()
    return {"employer accounts added": added, "employer accounts updated": updated, "employer accounts unchanged": unchanged}

# ---------------------------------------------------------------------------------------------------------------
# Employee bank details ("Employees & Employer" workbook: one sheet per company) and the IBFT bank codes

BANK_DETAIL_COLUMNS = ("EmployeeCode", "Employee Bank Name", "Employee Branch Code", "Employee Ac #", "Employee Ac Title", "Employer Ac #")


def import_employee_bank_details(db: Session, rows: list[list]) -> dict[str, Any]:
    """The finance workbook of who is paid into which account from which company account: Employee Bank Name / Branch Code / Ac # / Ac Title, the Employer's bank, branch,
    account and title, and the payment method. One sheet per company; the header row repeats on each sheet. The file is the newer source, so what it says replaces what the
    employee has (blank cells change nothing). The salary details get the bank and employer fields, and Employee information > Bank Information the bank, account, title and
    branch code. An employee without a salary setup gets the Bank Information only; a code that is not an employee is listed and skipped. Repeating the import changes nothing more."""
    from app.services import employer_banks

    found = Employees(db)
    salaries = {s.employee_id: s for s in db.scalars(select(EmployeeSalary))}
    # Salary Setup shows the employer's bank by the Employer Bank constant's name ("United Bank Limited", the file says "UBL") and the branch as "<branch> - <account title>"
    bank_names = {employer_banks.short_bank(str(row.cells[0])): str(row.cells[0]).strip() for row in db.scalars(select(ListRecord).where(ListRecord.screen == "constant-employer-bank", ListRecord.is_deleted.is_(False))) if row.cells}
    accounts = {account.number: account for account in employer_banks.accounts(db)}
    wanted_keys = (("bank", "Employee Bank Name"), ("branchCode", "Employee Branch Code"), ("accountNo", "Employee Ac #"), ("accountTitle", "Employee Ac Title"), ("paymentMethod", "PaymentMethod"),
                   ("employerBank", "Employer Bank Name"), ("employerBranch", "Employer Branch Name"), ("employerAccountNo", "Employer Ac #"), ("employerTitle", "Employer Ac Title"))
    profile_keys = (("Bank", "bank"), ("AccountNo", "accountNo"), ("AccountTitle", "accountTitle"), ("BranchCode", "branchCode"))
    col: dict[str, int] = {}
    updated = unchanged = replaced = profile_only = 0
    unknown: list[str] = []
    changes: list[str] = []
    for row in grid(rows):
        names = [text(cell) for cell in row]
        if "EmployeeCode" in names and "Employee Ac #" in names:  # a header row (the first sheet's and each following sheet's)
            col = {name: index for index, name in enumerate(names) if name}
            continue
        if not col or "EmployeeCode" not in col or not text(row[col["EmployeeCode"]]):
            continue
        code = text(row[col["EmployeeCode"]])
        employee = found.find(code)
        if employee is None:
            unknown.append(f"{code} {text(row[col['EmployeeName']]) if 'EmployeeName' in col else ''}".strip())
            continue
        values = {key: " ".join(text(row[col[header]]).split()) for key, header in wanted_keys if header in col and text(row[col[header]]) not in ("", "-", "--")}
        if "bank" in values:
            values["bank"] = employee_bank(values["bank"])
        if "employerBank" in values:
            values["employerBank"] = bank_names.get(employer_banks.short_bank(values["employerBank"]), values["employerBank"])
        if values.get("employerAccountNo") in accounts:
            values["branch"] = accounts[values["employerAccountNo"]].label
        salary = salaries.get(employee.id)
        touched = False
        if salary is not None:
            have = dict(salary.details or {})
            for key, value in values.items():
                if have.get(key) != value:
                    if have.get(key):
                        replaced += 1
                        changes.append(f"{employee.code} {key}: {have.get(key)} -> {value}")
                    have[key] = value
                    touched = True
            if touched:
                salary.details = have
        else:
            profile_only += 1
        profile = dict(employee.profile or {})
        for profile_key, key in profile_keys:
            if key in values and profile.get(profile_key) != values[key]:
                profile[profile_key] = values[key]
                touched = True
        if touched:
            employee.profile = profile
            updated += 1
        else:
            unchanged += 1
    db.flush()
    return {"employees updated": updated, "employees unchanged": unchanged, "values replaced": replaced, "employees without a salary setup (bank information only)": profile_only,
            "rows without an employee record": len(unknown), **({"not found": unknown[:20]} if unknown else {}), **({"replaced": changes[:40]} if changes else {})}


def bank_key(name: str) -> str:
    """A bank name reduced to what identifies it ("Alfalah Bank", "BANK ALFALAH" and "Bank Alfalah Limited" are one bank)."""
    words = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower()).split()
    return "".join(sorted(word for word in words if word not in ("limited", "ltd", "pakistan", "private", "the")))  # joined, so "BankIslami" and "Bank Islami" agree


def import_bank_codes(db: Session, rows: list[list]) -> dict[str, int]:
    """The IBFT bank codes (columns nift_bank_code and bank_name) into Organization > Constant > Employee Bank (name and code), which the bank advice file reads. A bank that is
    already in the list (by name, whatever the word order or "Limited") gets the code; a new one is added. Repeating the import changes nothing more."""
    rows = grid(rows)
    start, col = columns(rows, "nift_bank_code")
    existing = {bank_key(str(row.cells[0])): row for row in db.scalars(select(ListRecord).where(ListRecord.screen == "constant-employee-bank", ListRecord.is_deleted.is_(False))) if row.cells}
    added = coded = unchanged = 0
    for row in rows[start + 1:]:
        name, code = " ".join(text(row[col["bank_name"]]).split()), text(row[col["nift_bank_code"]])
        if not name or not code:
            continue
        found = existing.get(bank_key(name))
        if found is None:
            created = ListRecord(screen="constant-employee-bank", cells=[name, code], status="")
            db.add(created)
            existing[bank_key(name)] = created
            added += 1
            continue
        cells = [*(found.cells or []), ""][:2]
        if str(cells[1]).strip() != code and not (str(cells[0]).strip().lower() == "ubl" and str(cells[1]).strip()):  # UBL's own entry keeps its number
            found.cells = [cells[0], code]
            coded += 1
        else:
            unchanged += 1
    db.flush()
    return {"banks added": added, "codes set on banks already listed": coded, "banks unchanged": unchanged}


HANDLERS = {
    "shift-list": import_shift_list,
    "employer-banks": import_employer_banks,
    "employee-bank-details": import_employee_bank_details,
    "bank-codes": import_bank_codes,
    "payroll-disbursement": import_payroll_disbursement,
    "payroll-summary": import_payroll_summary,
    "salary-sheet": import_salary_sheet,
    "salary-change": import_salary_change,
    "attendance-detail": import_attendance_detail,
    "payroll-comparison": import_payroll_comparison,
}
TITLES = {
    "payroll summary": "payroll-summary", "salary sheet report": "salary-sheet", "salary change report": "salary-change",
    "attendance detail": "attendance-detail", "payroll comparison": "payroll-comparison",
}
# The summary first: it makes the payslips that the salary sheet then adds attendance to.
ORDER = ["shift-list", "employer-banks", "employee-bank-details", "bank-codes", "payroll-summary", "payroll-disbursement", "salary-sheet", "salary-change", "attendance-detail", "payroll-comparison"]


def kind_of(rows: list[list]) -> str | None:
    heads = {text(cell) for row in rows[:12] for cell in row}
    if {"nift_bank_code", "bank_name"} <= heads:
        return "bank-codes"  # the IBFT bank code list
    if {"EmployeeCode", "Employee Ac #", "Employer Ac #"} <= heads and not heads & {"Salary Period", "Processing Entity"}:
        return "employee-bank-details"  # who is paid into which account from which company account
    if {"Employer Ac #", "Employer Branch Name"} <= heads and "EmployeeCode" not in heads:
        return "employer-banks"  # the company accounts, not a payroll report
    if any({"Shifts", "Code", "EmployeeName"} <= {text(cell) for cell in row} for row in rows[:6]):
        return "shift-list"  # Inoviotech Schedules: one shift per employee
    if any(text(cell) == "Processing Entity" for row in rows[:12] for cell in row):
        return "payroll-disbursement"  # the Payroll Summary that also carries bank details and who paid it
    titles = " ".join(text(cell) for row in rows[:4] for cell in row).lower()
    for needle, kind in TITLES.items():
        if needle in titles:
            return kind
    return None

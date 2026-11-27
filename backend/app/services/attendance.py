"""Attendance arithmetic: which shift applies on a day, what status a day has, and the monthly close summary.

Shift times come from Attendance Settings > Shift Plan (records under ``catalog-shift``: name, code, start, end, ...,
"end on next day" in the eighth cell). The shift of a day is, in order: a shift override for that day, the shift the
employee's schedule template names for that day, or none. With no shift at all, Monday to Friday count as working
days without fixed times and the weekend as off days. A month's schedule covers its pay cycle (26th to 25th when
"Month Start Day" is 26): the days from the 26th follow the next month's schedule by weekday (see ``plan``).

Day status (the "Type" filter on Amend Attendance):
  gazetted holiday               -> Gazetted Holiday   (Present On Holiday / Missing Att On Holiday when punched)
  approved leave                 -> Leave / Half Day Leave
  off day (shift "OFF", weekend) -> Holiday            (Present On Holiday / Missing Att On Holiday when punched)
  working day                    -> Present / Missing Attendance (one punch) / Absent (no punch, day already passed)
Flags on present days: Late (in after shift start), Early (out before shift end).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Iterable

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import AttendanceDay, Employee, ListRecord, ScheduleTemplate, SettingValue, ShiftOverride, WorkSchedule
from app.services import leave as leave_service

OFF = "OFF"
# Part-day leave: the duration of the request -> the day status it gives, and the share of a day it takes.
PART_DAY_STATUS = {"Half Day": "Half Day Leave", "Quarter Day": "Quarter Day Leave"}
PART_DAY_SHARE = {"Half Day Leave": Decimal("0.5"), "Quarter Day Leave": Decimal("0.25")}
SHIFT_SCREEN = "catalog-shift"
PENALTY_SCREEN = "catalog-attendance-penalty-rule"
LEAVE_TYPE_SCREEN = "catalog-leave-type"
MAX_DAYS = 62


@dataclass(frozen=True)
class Shift:
    name: str
    start: str
    end: str
    overnight: bool
    grace: int = 0  # minutes after the start before an arrival counts as Late
    early_grace: int = 0  # minutes before the end that still count as a full day

    @property
    def minutes(self) -> int:
        length = _minutes(self.end) - _minutes(self.start)
        return length + 1440 if length <= 0 else length


@dataclass
class Plan:
    """The scheduled shift of one employee-day; `default` is what the schedule says before any override."""
    shift: str | None
    default: str | None
    overridden: bool = False


@dataclass
class DayResult:
    status: str
    flags: list[str] = field(default_factory=list)
    worked: int = 0  # minutes
    overtime: int = 0  # minutes beyond the shift (all worked minutes on off days and holidays)
    schedule_in: str = ""
    schedule_out: str = ""


def _minutes(value: str) -> int:
    hours, _, mins = (value or "0:0").partition(":")
    return int(hours or 0) * 60 + int(mins or 0)


def valid_time(value: str) -> bool:
    try:
        datetime.strptime(value, "%H:%M")
    except ValueError:
        return False
    return True


class RangeTooLarge(ValueError):
    """A date range (or employees x days) that would take far too much memory to build."""


MAX_SPAN_DAYS = 800
MAX_PLAN_CELLS = 150_000


def days_between(start: date, end: date) -> list[date]:
    if (end - start).days > MAX_SPAN_DAYS:
        raise RangeTooLarge("Choose a shorter date range.")
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


PAYROLL_SETUP_PREFIX = "payroll-setup:"


def cycle_start_day(db: Session, setup: str | None = None) -> int:
    """The day a pay cycle starts ("Month Start Day" of the payroll setup; 26 means the 26th to the 25th). 1 is the calendar month."""
    stmt = select(SettingValue).where(SettingValue.field == "monthStartDay", SettingValue.screen.like(f"{PAYROLL_SETUP_PREFIX}%")).order_by(SettingValue.id)
    rows = list(db.scalars(stmt))
    if setup:
        rows = [row for row in rows if row.screen == f"{PAYROLL_SETUP_PREFIX}{setup}"] or rows
    for row in rows:
        try:
            return max(1, min(28, int(float(row.value))))
        except (TypeError, ValueError):
            continue
    return 1


def period_of(start_day: int, year: int, month: int) -> tuple[date, date]:
    """First and last day of the pay cycle that ends in ``month``: 26 Sep - 25 Oct for October when the cycle starts on the 26th."""
    if start_day <= 1:
        return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    before_year, before_month = (year - 1, 12) if month == 1 else (year, month - 1)
    return date(before_year, before_month, min(start_day, calendar.monthrange(before_year, before_month)[1])), date(year, month, start_day - 1)


COVERAGE_SHARE, COVERAGE_MIN = 0.02, 5  # a day counts as loaded once this share of the staff (at least this many people) has punches
STALE_DAYS = 4  # "today" falls back to the last loaded day only when nothing newer than this many days is there


def data_through(db: Session, today: date) -> date | None:
    """The latest day up to `today` whose attendance has been loaded (punches for a fair share of the staff), or None when there is none."""
    active = db.scalar(select(func.count()).select_from(Employee).where(Employee.account_status == "Active")) or 0
    need = max(COVERAGE_MIN, int(active * COVERAGE_SHARE))
    row = db.execute(
        select(AttendanceDay.day).where(AttendanceDay.day <= today, AttendanceDay.day >= today - timedelta(days=366), or_(AttendanceDay.time_in != "", AttendanceDay.time_out != ""))
        .group_by(AttendanceDay.day).having(func.count() >= need).order_by(AttendanceDay.day.desc()).limit(1)
    ).first()
    return row[0] if row else None


def effective_day(db: Session, today: date) -> tuple[date, date | None]:
    """(the day dashboards should treat as "today", the last loaded day when that differs). With attendance loaded up to a few days ago
    (or later) it is today itself; when the newest data is older, dashboards show that last loaded day instead of an empty today."""
    through = data_through(db, today)
    if through is None or (today - through).days < STALE_DAYS:
        return today, None
    return through, through


DEFAULT_LATE_GRACE = 30  # the company's rule: 30 minutes of grace before a late arrival
RULES_SCREEN = "attendance-general"


def grace_minutes(db: Session) -> tuple[int, int]:
    """(late grace, early-leaving grace) in minutes from General Attendance Setting."""
    saved = {row.field: row.value for row in db.scalars(select(SettingValue).where(SettingValue.screen == RULES_SCREEN, SettingValue.field.in_(["lateGraceMinutes", "earlyGraceMinutes"])))}

    def number(key: str, default: int) -> int:
        try:
            return max(0, min(180, int(float(saved.get(key, default)))))
        except (TypeError, ValueError):
            return default

    return number("lateGraceMinutes", DEFAULT_LATE_GRACE), number("earlyGraceMinutes", 0)


def shifts(db: Session) -> dict[str, Shift]:
    """Name → Shift for evaluation. Inactive rows are included so frozen ``· until`` snapshots (and
    deactivated plans still named on past schedule days) keep resolving Scheduled Hrs."""
    found: dict[str, Shift] = {}
    late, early = grace_minutes(db)
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == SHIFT_SCREEN, ListRecord.is_deleted.is_(False))):
        cells = row.cells if isinstance(row.cells, list) else []
        if len(cells) < 4 or not cells[0]:
            continue
        found[str(cells[0])] = Shift(str(cells[0]), str(cells[2] or ""), str(cells[3] or ""), len(cells) > 7 and cells[7] == "Yes", late, early)
    return found


# The first day planned by pay cycle (owner, 17 Nov 2026: "if shift change of any employee in between month it will update shift on whole month 26 to 25").
# It is the start of the November 2026 cycle, the one open when the rule came in; earlier cycles keep the calendar-month plan their attendance close and
# payroll were worked out with, so closed and paid months do not change (decision 95).
CYCLE_PLAN_FROM = date(2026, 10, 26)


def pay_month(day: date, start_day: int) -> tuple[int, int]:
    """(year, month) of the pay cycle a day is in, named after the month the cycle ends in: 29 Oct is in November (26 Oct - 25 Nov) when cycles start on the 26th."""
    if start_day <= 1 or day.day < start_day:
        return day.year, day.month
    return (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)


def schedule_reach(db: Session, year: int, month: int) -> tuple[date, date]:
    """First and last day a schedule of ``month`` can decide: its pay cycle (from the 26th of the month before) and the days after the 25th of its own month,
    which follow it until the next month has a schedule. Everything that changes a month's schedule recomputes this range."""
    first, _ = period_of(cycle_start_day(db), year, month)
    if first < CYCLE_PLAN_FROM:
        first = date(year, month, 1)
    return min(first, date(year, month, 1)), date(year, month, calendar.monthrange(year, month)[1])


def plan(db: Session, employee_ids: list[int], start: date, end: date) -> dict[tuple[int, date], Plan]:
    """The shift of every employee-day in the range. A month's schedule covers its whole pay cycle: with cycles starting on the 26th, the days from the 26th
    belong to the next month's cycle and take the shift the person has in that month's schedule on the same weekday (so a shift changed in November also
    changes 26-31 Oct). They keep their own calendar day's shift while the person has no schedule in that next month, and days before CYCLE_PLAN_FROM keep the
    calendar-month plan. A shift override for the day always wins."""
    if len(employee_ids) * max(1, (end - start).days + 1) > MAX_PLAN_CELLS:
        raise RangeTooLarge("Too many employees for this date range. Narrow the filters or the dates.")
    cycle = cycle_start_day(db)
    span = days_between(start, end)
    months = {(day.year, day.month) for day in span} | {pay_month(day, cycle) for day in span}
    assigned: dict[tuple[int, int, int], str] = {}
    if employee_ids:
        for row in db.scalars(select(WorkSchedule).where(WorkSchedule.employee_id.in_(employee_ids))):
            if (row.year, row.month) in months and row.employee_id:
                assigned[(row.employee_id, row.year, row.month)] = row.schedule_name
    templates = {(t.name, t.year, t.month): t.days or {} for t in db.scalars(select(ScheduleTemplate)) if (t.year, t.month) in months}
    overrides: dict[tuple[int, date], str] = {}
    if employee_ids:
        stmt = select(ShiftOverride).where(ShiftOverride.employee_id.in_(employee_ids), ShiftOverride.day >= start, ShiftOverride.day <= end)
        overrides = {(row.employee_id, row.day): row.shift for row in db.scalars(stmt)}
    by_weekday: dict[tuple[str, int, int], dict[int, str]] = {}
    result: dict[tuple[int, date], Plan] = {}
    for employee_id in employee_ids:
        for day in span:
            name = assigned.get((employee_id, day.year, day.month))
            default = (templates.get((name, day.year, day.month)) or {}).get(str(day.day)) if name else None
            cycle_month = pay_month(day, cycle)
            ahead = assigned.get((employee_id, *cycle_month)) if cycle_month != (day.year, day.month) and day >= CYCLE_PLAN_FROM else None
            if ahead:  # a day from the 26th on: the shift of the month its pay cycle is named after
                key = (ahead, *cycle_month)
                if key not in by_weekday:
                    by_weekday[key] = _weekday_shifts(templates.get(key) or {}, *cycle_month)
                default = by_weekday[key].get(day.weekday(), default)
            override = overrides.get((employee_id, day))
            result[(employee_id, day)] = Plan(override if override is not None else default, default, override is not None)
    return result


def _weekday_shifts(days: dict, year: int, month: int) -> dict[int, str]:
    """Map weekday (Mon=0) → the shift a month template has most often on that weekday (the earliest one on a tie), so one odd Saturday does not make every Saturday a working day."""
    seen: dict[int, dict[str, int]] = {}
    for key in sorted(days, key=lambda value: int(value) if str(value).isdigit() else 0):
        try:
            day = date(year, month, int(key))
        except (TypeError, ValueError):
            continue
        if days[key]:
            counts = seen.setdefault(day.weekday(), {})
            counts[days[key]] = counts.get(days[key], 0) + 1
    return {weekday: max(counts, key=counts.get) for weekday, counts in seen.items()}


def punches(db: Session, employee_ids: list[int], start: date, end: date) -> dict[tuple[int, date], AttendanceDay]:
    if not employee_ids:
        return {}
    stmt = select(AttendanceDay).where(AttendanceDay.employee_id.in_(employee_ids), AttendanceDay.day >= start, AttendanceDay.day <= end)
    return {(row.employee_id, row.day): row for row in db.scalars(stmt)}


def paid_leave_types(db: Session) -> set[str]:
    paid = set()
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == LEAVE_TYPE_SCREEN, ListRecord.is_deleted.is_(False))):
        cells = row.cells if isinstance(row.cells, list) else []
        if cells and (len(cells) < 7 or cells[6] != "No"):
            paid.add(str(cells[0]))
    return paid


def leaves(db: Session, employee_ids: Iterable[int], start: date, end: date) -> dict[tuple[int, date], tuple[str, str]]:
    """(employee, day) -> (leave type, duration) for approved leave requests."""
    wanted = {str(item) for item in employee_ids}
    found: dict[tuple[int, date], tuple[str, str]] = {}
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == leave_service.LEAVE_SCREEN, ListRecord.is_deleted.is_(False))):
        if row.status not in leave_service.APPROVED or not row.cells or not isinstance(row.cells[0], dict):
            continue
        data = row.cells[0]
        if str(data.get("employeeId")) not in wanted:
            continue
        values = data.get("values") or {}
        first, last = leave_service.parse_day(values.get("FromDate")), leave_service.parse_day(values.get("ToDate"))
        if not first or not last:
            continue
        for day in days_between(max(first, start), min(last, end)) if first <= end and last >= start else []:
            found[(int(data["employeeId"]), day)] = (str(values.get("LeaveType") or ""), str(values.get("Duration") or "Full Day"))
    return found


def _stamp(day: date | None, fallback: date, value: str) -> datetime | None:
    if not value or not valid_time(value):
        return None
    return datetime.combine(day or fallback, datetime.strptime(value, "%H:%M").time())


def evaluate(day: date, scheduled: Plan | None, punch: AttendanceDay | None, holidays: set[date], leave: tuple[str, str] | None,
             table: dict[str, Shift], today: date, station: str = "") -> DayResult:
    if hasattr(holidays, "for_station"):
        holidays = holidays.for_station(station)
    shift_name = scheduled.shift if scheduled else None
    shift = table.get(shift_name or "")
    working = (shift_name not in (None, "", OFF)) if scheduled and scheduled.shift is not None else day.weekday() < 5
    if shift_name == OFF:
        working = False
    sched_in = shift.start if shift else ""
    sched_out = shift.end if shift else ""
    time_in = _stamp(punch.date_in if punch else None, day, punch.time_in if punch else "")
    time_out = _stamp(punch.date_out if punch else None, day, punch.time_out if punch else "")
    if time_in and time_out and time_out <= time_in:
        time_out += timedelta(days=1)
    worked = int((time_out - time_in).total_seconds() // 60) if time_in and time_out else 0
    punched = bool(time_in or time_out)
    result = DayResult("", [], worked, 0, sched_in, sched_out)

    if day in holidays or not working:
        gazetted = day in holidays
        if time_in and time_out:
            result.status, result.overtime = "Present On Holiday", worked
        elif punched:
            result.status = "Missing Att On Holiday"
        else:
            result.status = "Gazetted Holiday" if gazetted else "Holiday"
        return result
    if leave and not punched:
        result.status = PART_DAY_STATUS.get(leave[1], "Leave")
        return result
    if time_in and time_out:
        result.status = "Present"
        if shift:
            start_at = datetime.combine(day, datetime.strptime(shift.start, "%H:%M").time()) if valid_time(shift.start) else None
            end_at = start_at + timedelta(minutes=shift.minutes) if start_at else None
            if start_at and time_in > start_at + timedelta(minutes=shift.grace):
                result.flags.append("Late")
            if end_at and time_out < end_at - timedelta(minutes=shift.early_grace):
                result.flags.append("Early")
            result.overtime = max(0, worked - shift.minutes)
        if leave and leave[1] in PART_DAY_STATUS:
            result.status = PART_DAY_STATUS[leave[1]]
        return result
    if time_in and not time_out and day == today:
        # Signed in today and still working: present (late when after the shift start), not a missing entry yet.
        result.status = "Present"
        start_at = datetime.combine(day, datetime.strptime(shift.start, "%H:%M").time()) if shift and valid_time(shift.start) else None
        if start_at and time_in > start_at + timedelta(minutes=shift.grace):
            result.flags.append("Late")
        return result
    if punched:
        result.status = "Missing Attendance"
        return result
    result.status = "Absent" if day < today else ""
    return result


# A day with only one punch (Missing Attendance) is a day the person was there and missed the other punch, so every count of present days includes it; the Missing figure stays beside it.
MISSING_STATUSES = ("Missing Attendance", "Missing Att On Holiday")


def is_present(status: str) -> bool:
    """Present, Present On Holiday or a day with a missing punch."""
    return status.startswith("Present") or status in MISSING_STATUSES


PAY_DAYS = 30  # every month is paid as 30 days, whether the cycle has 28, 29, 30 or 31 calendar days


@dataclass
class Summary:
    employee: Employee
    total: int = 0
    scheduled: int = 0
    present: int = 0
    on_holiday: int = 0
    holidays: int = 0
    gazetted: int = 0
    special: int = 0
    absent: int = 0
    missing: int = 0
    irregular: int = 0
    lwp: Decimal = Decimal(0)
    lwop: Decimal = Decimal(0)
    sandwich: int = 0
    club: int = 0
    cycle: int = 0  # calendar days of the pay cycle
    unemployed: int = 0  # days of the cycle before the joining date
    flags: dict[str, int] = field(default_factory=dict)
    penalties: list[tuple[str, int, Decimal]] = field(default_factory=list)
    ot_weekday: int = 0
    ot_holiday: int = 0
    ot_gazetted: int = 0

    @property
    def paid(self) -> Decimal:
        """Paid days: 30 for a month worked from its first day (whether the cycle has 28, 29, 30 or 31 days), the days employed (at most 30) for a joiner, less the days absent
        and on leave without pay."""
        days = min(PAY_DAYS, max(0, self.cycle - self.unemployed)) if self.unemployed else PAY_DAYS
        return max(Decimal(0), Decimal(days) - self.absent - self.lwop)

    @property
    def penalty(self) -> Decimal:
        return sum((amount for _, _, amount in self.penalties), Decimal(0))

    @property
    def deduction(self) -> Decimal:
        return Decimal(self.absent) + self.lwop + self.penalty


def penalty_rules(db: Session) -> list[dict]:
    rules = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == PENALTY_SCREEN, ListRecord.is_deleted.is_(False))):
        cells = row.cells if isinstance(row.cells, list) else []
        if len(cells) < 11:
            continue
        try:
            rules.append({"group": cells[1] or "--ALL--", "flag": cells[2], "count": int(cells[4] or 0), "quantity": Decimal(str(cells[6] or "0")),
                          "frequency": cells[7] or "Once", "exempted": int(cells[10] or 0)})
        except (ValueError, ArithmeticError):
            continue
    return rules


def _apply_penalties(summary: Summary, rules: list[dict]) -> None:
    counts = {**summary.flags, "Missing Entry": summary.missing, "Absent": summary.absent}
    for rule in rules:
        if rule["group"] not in ("--ALL--", summary.employee.employee_group) or rule["count"] <= 0:
            continue
        seen = max(0, counts.get(rule["flag"], 0) - rule["exempted"])
        times = seen // rule["count"]
        amount = rule["quantity"] * (times if rule["frequency"] == "Every Time" else min(times, 1))
        summary.penalties.append((rule["flag"], counts.get(rule["flag"], 0), amount))
    for flag in ("Late", "Early"):
        if not any(item[0] == flag for item in summary.penalties) and summary.flags.get(flag):
            summary.penalties.append((flag, summary.flags[flag], Decimal(0)))


def refresh_status(db: Session, employee_ids: list[int], start: date, end: date) -> int:
    """Re-evaluate the stored status and flags of punched days. Returns the number of employees touched."""
    table, holidays, today = shifts(db), leave_service.holidays(db), date.today()
    plans, taken = plan(db, employee_ids, start, end), leaves(db, employee_ids, start, end)
    stations = {row[0]: row[1] for row in db.execute(select(Employee.id, Employee.station).where(Employee.id.in_(employee_ids)))} if employee_ids else {}
    touched = set()
    for (employee_id, day), punch in punches(db, employee_ids, start, end).items():
        result = evaluate(day, plans.get((employee_id, day)), punch, holidays, taken.get((employee_id, day)), table, today, stations.get(employee_id, ""))
        punch.status, punch.flags = result.status, result.flags
        touched.add(employee_id)
    return len(touched)


def close_summary(db: Session, employees: list[Employee], year: int, month: int, today: date, start: date | None = None, end: date | None = None) -> list[Summary]:
    if start is None or end is None:
        start, end = period_of(cycle_start_day(db), year, month)
    ids = [employee.id for employee in employees]
    table, holidays = shifts(db), leave_service.holidays(db)
    plans, punched, taken = plan(db, ids, start, end), punches(db, ids, start, end), leaves(db, ids, start, end)
    paid_types, rules = paid_leave_types(db), penalty_rules(db)
    out = []
    for employee in employees:
        summary = Summary(employee, total=PAY_DAYS, cycle=(end - start).days + 1)
        joined = leave_service.parse_day(employee.joining_date)
        for day in days_between(start, end):
            if joined and day < joined:
                summary.unemployed += 1
                continue  # before the joining date nothing is scheduled, present or absent
            leave = taken.get((employee.id, day))
            result = evaluate(day, plans.get((employee.id, day)), punched.get((employee.id, day)), holidays, leave, table, today, employee.station)
            status = result.status
            if status in ("Present", "Missing Attendance", "Absent", "Leave", "Half Day Leave", "Quarter Day Leave", ""):
                summary.scheduled += 1
            if status == "Present":
                summary.present += 1
                summary.ot_weekday += result.overtime
            elif status == "Present On Holiday":
                summary.on_holiday += 1
                if day in holidays:
                    summary.ot_gazetted += result.overtime
                else:
                    summary.ot_holiday += result.overtime
            elif status == "Holiday":
                summary.holidays += 1
            elif status == "Gazetted Holiday":
                summary.gazetted += 1
            elif status == "Absent":
                summary.absent += 1
            elif status in MISSING_STATUSES:
                summary.missing += 1  # one punch only: counted as missing and also as a day present (on a holiday: present on holiday)
                if status == "Missing Attendance":
                    summary.present += 1
                else:
                    summary.on_holiday += 1
            elif status in ("Leave", "Half Day Leave", "Quarter Day Leave"):
                share = PART_DAY_SHARE.get(status, Decimal(1))
                if leave and leave[0] in paid_types:
                    summary.lwp += share
                else:
                    summary.lwop += share
                if status in PART_DAY_SHARE and punched.get((employee.id, day)):
                    summary.present += 1
            for flag in result.flags:
                summary.flags[flag] = summary.flags.get(flag, 0) + 1
            if result.flags:
                summary.irregular += 1
        _apply_penalties(summary, rules)
        out.append(summary)
    return out


def set_override(db: Session, employee_id: int, day: date, shift: str | None, by: str) -> None:
    row = db.scalar(select(ShiftOverride).where(ShiftOverride.employee_id == employee_id, ShiftOverride.day == day))
    if shift is None:
        if row:
            db.delete(row)
        return
    if row is None:
        row = ShiftOverride(employee_id=employee_id, day=day, shift=shift)
        db.add(row)
    row.shift, row.modified_by = shift, by


def check_punch(day: date, time_in: str, time_out: str, date_in: date | None, date_out: date | None, today: date | None = None) -> None:
    """Raise ValueError when a punch cannot be right: a day in the future, or an out before the in."""
    if day > (today or date.today()):
        raise ValueError("Attendance cannot be recorded for a future date.")
    if time_in and time_out and valid_time(time_in) and valid_time(time_out):
        start = datetime.combine(date_in or day, datetime.strptime(time_in, "%H:%M").time())
        end = datetime.combine(date_out or date_in or day, datetime.strptime(time_out, "%H:%M").time())
        if end <= start:
            raise ValueError("Time Out must be after Time In. For a night shift set Date Out to the next day.")
        if end - start > timedelta(hours=24):
            raise ValueError("Time Out is more than a day after Time In. Check Date Out: for a night shift it is the next day.")


def check_request(screen: str, data: dict) -> None:
    """Sanity checks on a new attendance-style request; raises ValueError with a message for the user."""
    values = data.get("values") or {}
    if screen == "attendance-request":
        day = leave_service.parse_day(values.get("AttendanceDate"))
        if day:
            date_in, date_out = leave_service.parse_day(values.get("InDate")), leave_service.parse_day(values.get("OutDate"))
            check_punch(day, str(values.get("InTime") or ""), str(values.get("OutTime") or ""), date_in, date_out)
            # a day is one shift: the punches fall on the attendance date or the day after it (a night shift), never weeks away, even when only one of them is sent
            for label, value in (("In Date", date_in), ("Out Date", date_out)):
                if value and not day - timedelta(days=1) <= value <= day + timedelta(days=1):
                    raise ValueError(f"{label} must be the Attendance Date or the day next to it.")
    elif screen == "worksheet":
        start, end = str(values.get("StartTime") or ""), str(values.get("EndTime") or "")
        if valid_time(start) and valid_time(end) and end <= start:
            raise ValueError("End Time must be after Start Time.")


PREVIOUS_KEYS = ("PreviousInDate", "PreviousInTime", "PreviousOutDate", "PreviousOutTime")


def remember_previous(db: Session, screen: str, data: dict) -> None:
    """Write into an Attendance Request the sign in and out its day holds right now ("Previous Data" of the comparison), before an approval replaces them.

    The server writes them, whoever files the request (an employee for themselves, HR, the HR Assistant); whatever the form sent under these keys is dropped."""
    values = data.get("values")
    if screen != "attendance-request" or not isinstance(values, dict):
        return
    for key in PREVIOUS_KEYS:
        values.pop(key, None)
    day = leave_service.parse_day(values.get("AttendanceDate"))
    try:
        employee_id = int(data.get("employeeId"))
    except (TypeError, ValueError):
        return
    row = punches(db, [employee_id], day, day).get((employee_id, day)) if day else None
    if row is None:
        return
    if row.time_in:
        values["PreviousInDate"], values["PreviousInTime"] = (row.date_in or day).isoformat(), row.time_in
    if row.time_out:
        out_day = row.date_out or (day + timedelta(days=1) if row.time_in and row.time_out < row.time_in else day)  # no date kept: an out before the in is the next morning
        values["PreviousOutDate"], values["PreviousOutTime"] = out_day.isoformat(), row.time_out


def apply_approved(db: Session, screen: str, data: dict, by: str) -> None:
    """What a final approval changes in attendance: the corrected punches, the requested shift, or swapped shifts."""
    values = data.get("values") or {}
    try:
        employee_id = int(data.get("employeeId"))
    except (TypeError, ValueError):
        return
    if screen == "attendance-request":
        day = leave_service.parse_day(values.get("AttendanceDate"))
        time_in, time_out = str(values.get("InTime") or ""), str(values.get("OutTime") or "")
        if not day or not (valid_time(time_in) or valid_time(time_out)):
            return
        row = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == employee_id, AttendanceDay.day == day))
        if row is None:
            row = AttendanceDay(employee_id=employee_id, day=day)
            db.add(row)
        if valid_time(time_in):
            row.date_in, row.time_in = leave_service.parse_day(values.get("InDate")) or day, time_in
        if valid_time(time_out):
            row.date_out, row.time_out = leave_service.parse_day(values.get("OutDate")) or day, time_out
        row.source, row.modified_by = "request", by
    elif screen == "shift-request":
        day = leave_service.parse_day(values.get("ShiftDate"))
        if day and values.get("DesiredShift"):
            set_override(db, employee_id, day, str(values["DesiredShift"]), by)
    elif screen == "shift-transfer-request" and values.get("ShiftRequestType", "Swap") == "Swap":
        start, end = leave_service.parse_day(values.get("FromDate")), leave_service.parse_day(values.get("ToDate"))
        other = db.scalar(select(Employee).where(Employee.name == str(values.get("ToEmployee") or "")))
        if not start or not end or not other or end < start or (end - start).days >= MAX_DAYS:
            return
        plans = plan(db, [employee_id, other.id], start, end)
        for day in days_between(start, end):
            mine, theirs = plans[(employee_id, day)].shift, plans[(other.id, day)].shift
            set_override(db, employee_id, day, theirs or OFF, by)
            set_override(db, other.id, day, mine or OFF, by)

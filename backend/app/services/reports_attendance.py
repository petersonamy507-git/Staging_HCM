"""Reports: attendance (providers added after the first report engine in reports.py; each registers with @report and replaces an earlier provider of the same id).

Location Detail, Location Wise Activity and Machine Logs read the raw punches the biometric devices reported (`device_punches`, one row per punch with the name of the
device, which is the "location"). Punches read before that table existed are not there: for those days the first and last punch of the attendance day that the device
recorded (`attendance_days`, source `device`) stand in, and the report's note says so.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.models import AttendanceDay, DevicePunch, Employee
from app.services import attendance as att
from app.services.reports import Ctx, ReportError, Result, dept, fmt, numbered, records, report  # noqa: F401  (the contract: see docs/06-logics/reports.md)

# Report ids in this module that need the payroll permission (salary data).
PAYROLL_IDS: set[str] = set()

NO_DEVICE = "Not recorded"
MAX_DAYS = 62  # day-level reports are limited to 62 days (docs/06-logics/reports.md)


@dataclass
class Punch:
    employee: Employee
    at: datetime
    device: str  # the device's name; empty when it is not known
    code: str
    source: str  # "device_punches" (a raw punch) or "attendance_days" (the first or last punch of a stored day)

    @property
    def place(self) -> str:
        return self.device or NO_DEVICE


def _details(e: Employee) -> str:
    return f"Station : {e.station or '--'} / Department : {dept(e) or '--'} / Group : {e.employee_group or '--'} / Designation : {e.designation or '--'}"


def _clock(stamp: datetime, seconds: bool = True) -> str:
    return stamp.strftime("%H:%M:%S" if seconds else "%H:%M")


def _span(ctx: Ctx, single: str = "") -> tuple[date, date]:
    """The days asked for: the single `single` date when the form has one, else From/To Date; today when none is given."""
    one = ctx.day(single) if single else None
    if one:
        return one, one
    if ctx.day("from_date") and ctx.day("to_date"):
        start, end = ctx.period()
    else:
        start = end = ctx.today
    if (end - start).days >= MAX_DAYS:
        raise ReportError(f"Choose at most {MAX_DAYS} days.")
    return start, end


def punches_between(ctx: Ctx, start: date, end: date) -> tuple[list[Punch], dict[str, int]]:
    """Every punch of the chosen employees from `start` to `end`: raw device punches first; for an employee and day that has none, the first and last punch of the
    attendance day the device recorded. The counts say how many punches came from each source."""
    employees = {e.id: e for e in ctx.employees}
    counts = {"device_punches": 0, "attendance_days": 0}
    if not employees:
        return [], counts
    low, high = datetime.combine(start, time.min), datetime.combine(end + timedelta(days=1), time.min)
    by_code = {e.punch.strip(): e for e in ctx.employees if (e.punch or "").strip()}
    where = [DevicePunch.punched_at >= low, DevicePunch.punched_at < high]
    owned = DevicePunch.employee_id.in_(list(employees))
    where.append(or_(owned, and_(DevicePunch.employee_id.is_(None), DevicePunch.punch_code.in_(list(by_code)))) if by_code else owned)
    found: list[Punch] = []
    covered: set[tuple[int, date]] = set()
    try:
        with ctx.db.begin_nested():
            raw = list(ctx.db.scalars(select(DevicePunch).where(*where).order_by(DevicePunch.punched_at, DevicePunch.id)))
    except SQLAlchemyError:  # the device_punches migration is not applied yet: the stored attendance days still answer
        raw = []
    for row in raw:
        employee = employees.get(row.employee_id) if row.employee_id else by_code.get(row.punch_code.strip())
        if employee is None:
            continue
        found.append(Punch(employee, row.punched_at, row.device, row.punch_code, "device_punches"))
        covered.add((employee.id, row.punched_at.date()))
    counts["device_punches"] = len(found)
    held = ctx.db.scalars(select(AttendanceDay).where(
        AttendanceDay.employee_id.in_(list(employees)), AttendanceDay.source == "device", AttendanceDay.day >= start - timedelta(days=1), AttendanceDay.day <= end))
    for row in held:
        employee = employees[row.employee_id]
        for stamp_day, stamp_time in ((row.date_in or row.day, row.time_in), (row.date_out, row.time_out)):
            if not stamp_day or not stamp_time or not att.valid_time(stamp_time):
                continue
            stamp = datetime.combine(stamp_day, datetime.strptime(stamp_time, "%H:%M").time())
            if not low <= stamp < high or (employee.id, stamp.date()) in covered:
                continue
            found.append(Punch(employee, stamp, "", (employee.punch or "").strip(), "attendance_days"))
            counts["attendance_days"] += 1
    found.sort(key=lambda p: (p.employee.code, p.at, p.device))
    return found, counts


def source_note(counts: dict[str, int]) -> str:
    raw, stored = counts["device_punches"], counts["attendance_days"]
    if not raw and not stored:
        return "No punches were found for these employees and days. The device punch table (device_punches) fills with each device read, and no attendance day recorded by a device matches."
    if not stored:
        return f"Source: raw device punches (device_punches), {raw} punches."
    later = "No raw device punches are stored for these days yet (they are kept from the next device read), so " if not raw else f"{raw} punches come from raw device punches (device_punches); for the days with none, "
    return later + f"the first and last punch of each attendance day recorded by a device (attendance_days, source device) are shown instead, {stored} punches. The device name was not kept for those, so their location is \"{NO_DEVICE}\"."


def _groups(ctx: Ctx, e: Employee) -> list[str]:
    parts = []
    if ctx.on("grouping_department_wise"):
        parts.append(f"Department : {dept(e) or '--'}")
    if ctx.on("grouping_station_wise"):
        parts.append(f"Station : {e.station or '--'}")
    return parts


@report("locationDetail")
def location_detail(ctx: Ctx) -> Result:
    """Per employee, day and location (the device's name): the first and last punch (Show Summarize View), or every in/out pair of punches in time order when it is off."""
    start, end = _span(ctx, "date")
    events, counts = punches_between(ctx, start, end)
    summarize = ctx.toggles.get("show_summarize_view", True)
    grouped: dict[tuple[int, date, str], list[Punch]] = defaultdict(list)
    for item in events:
        grouped[(item.employee.id, item.at.date(), item.place)].append(item)
    lines: list[tuple[tuple, list[str], str]] = []
    for (_eid, day, place), items in grouped.items():
        e = items[0].employee
        stamps = sorted(item.at for item in items)
        pairs = [(stamps[0], stamps[-1] if len(stamps) > 1 else None)] if summarize else [(stamps[at], stamps[at + 1] if at + 1 < len(stamps) else None) for at in range(0, len(stamps), 2)]
        for first, last in pairs:
            seconds = items[0].source == "device_punches"
            out = _clock(last, seconds) if last else "--"
            if last and last.date() != first.date():
                out += f" ({last.strftime('%d-%b')})"
            group = " | ".join(_groups(ctx, e))
            lines.append(((group, e.code, day, first), [f"{e.code} - {e.name}", _details(e), fmt(day), place, _clock(first, seconds), out], group))
    lines.sort(key=lambda line: line[0])
    rows, headers, shown = [], {}, None
    for _key, cells, group in lines:
        if group and group != shown:
            headers[len(rows)] = group
        shown = group
        rows.append(cells)
    when = fmt(start) if start == end else f"{fmt(start)} to {fmt(end)}"
    return Result("Location Detail", ["S#", "Employee", "Details", "Date", "Location", "In Time", "Out Time"], numbered(rows), subtitle=when, note=source_note(counts), headers=headers)


@report("locationWiseActivityReport")
def location_activity(ctx: Ctx) -> Result:
    """Per location (the device's name) and date: who punched there, with the first and last punch time and how many punches."""
    start, end = _span(ctx)
    events, counts = punches_between(ctx, start, end)
    places: dict[str, dict[tuple[date, str], list[Punch]]] = defaultdict(lambda: defaultdict(list))
    for item in events:
        places[item.place][(item.at.date(), item.employee.code)].append(item)
    rows, headers = [], {}
    for place in sorted(places, key=lambda name: (name == NO_DEVICE, name.lower())):
        people, total = {code for _day, code in places[place]}, sum(len(items) for items in places[place].values())
        headers[len(rows)] = f"Location : {place} | Employees : {len(people)} | Punches : {total}"
        for (day, _code), items in sorted(places[place].items()):
            e, stamps = items[0].employee, sorted(item.at for item in items)
            seconds = items[0].source == "device_punches"
            rows.append([fmt(day), e.code, e.name, _details(e), _clock(stamps[0], seconds), _clock(stamps[-1], seconds) if len(stamps) > 1 else "--", str(len(stamps))])
    return Result("Location Wise Activity Report", ["S#", "Date", "Employee Code", "Employee Name", "Details", "First Punch", "Last Punch", "Punches"], numbered(rows),
                  subtitle=f"{fmt(start)} to {fmt(end)}", note=source_note(counts), headers=headers)


@report("machineLogReport")
def machine_logs(ctx: Ctx) -> Result:
    """Every punch of the chosen employees in the date range with the machine (device) that took it. "Till Yesterday" leaves today's punches out. No punch is ever deleted
    here, so Is Deleted is always No."""
    start, end = _span(ctx)
    if ctx.get("duration") == "Till Yesterday":
        end = min(end, ctx.today - timedelta(days=1))
    events, counts = punches_between(ctx, start, end) if start <= end else ([], {"device_punches": 0, "attendance_days": 0})
    rows = [[item.employee.code, item.employee.name, item.code or "--", fmt(item.at.date()), _clock(item.at, item.source == "device_punches"), item.place, "No"] for item in events]
    return Result("Machine Logs Report", ["S#", "Employee Code", "Employee Name", "Punch Code", "Date", "Time", "Machine", "Is Deleted"], numbered(rows),
                  subtitle=f"{fmt(start)} to {fmt(end)}", note=source_note(counts))


# Shift Plan Detail Report: what each shift of Attendance Settings > Shift Plan holds, in the order FlowHCM prints it. The values are the shift's own cells
# (`catalog-shift`, positions as in src/data/catalogs.ts); a column the shift has no value for shows "--".
SHIFT_REPORT_COLUMNS: list[tuple[str, int | None]] = [
    ("Shift Code", 1), ("Shift Name", 0), ("Start Time", 2), ("End Time", 3), ("Break Time", None), ("Sign In Start Time Limit", 4), ("Sign In End Time Limit", 5),
    ("Sign Out Start Time Limit", 13), ("Sign Out End Time Limit", 14), ("Shift Rule Based", 15), ("Created On", None), ("Created By", None), ("Modified On", None), ("Modified By", None),
    ("Status", None), ("Flag Late From Time", 16), ("Flag Late To Time", 17), ("Late Start On Next Day", 18), ("Late End On Next Day", 19),
    ("Flag Early From Time", 20), ("Flag Early To Time", 21), ("Early Start On Next Day", 22), ("Early End On Next Day", 23),
    ("Flag Half Day From Time", 24), ("Flag Half Day To Time", 25), ("Half Day Start On Next Day", 26), ("Half Day End On Next Day", 27),
    ("Hour For Short Days", 28), ("Is Between Shift (Short Timed)", 29), ("Hour For Absent Short", 30), ("Is Between Shift (Absent For Short Timed)", 31),
]


SHIFT_TIME_CELLS = {2, 3, 4, 5, 9, 10, 11, 12, 13, 14, 16, 17, 20, 21, 24, 25}  # the time-of-day cells of a shift


def _clock12(value: str) -> str:
    """"20:00" -> "08:00:00 PM" (as FlowHCM prints a shift time); anything else is left as it is."""
    parts = value.split(":")
    if len(parts) in (2, 3) and all(p.isdigit() for p in parts):
        hour, minute, second = int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) == 3 else 0
        if hour < 24 and minute < 60 and second < 60:
            return time(hour, minute, second).strftime("%I:%M:%S %p")
    return value


def _stamp(value: datetime | None) -> str:
    return value.strftime("%d-%b-%Y %I:%M %p") if value else "--"


@report("shiftPlanReport")
def shift_plan_detail(ctx: Ctx) -> Result:
    """One row per shift, filtered by Shift Name and Shift Code (a part of either)."""
    name, code = ctx.get("shift_name").lower(), ctx.get("shift_code").lower()
    rows = []
    for row in records(ctx.db, "catalog-shift"):
        cells = [str(c) if c is not None else "" for c in (row.cells if isinstance(row.cells, list) else [])]
        cells += [""] * (32 - len(cells))
        cells = [_clock12(c) if at in SHIFT_TIME_CELLS else c for at, c in enumerate(cells)]
        if name not in cells[0].lower() or code not in cells[1].lower():
            continue
        extra = {
            "Break Time": f"{cells[9] or '00:00:00'}-{cells[10] or '00:00:00'}" if cells[8] == "Yes" else "00:00:00-00:00:00",
            "Created On": _stamp(row.created_at), "Created By": row.created_by or "--",
            "Modified On": _stamp(row.updated_at) if row.modified_by else "--", "Modified By": row.modified_by or "--",
            "Status": "Inactive" if row.status == "Inactive" else "Active",
        }
        rows.append([extra[label] if at is None else (cells[at] or "--") for label, at in SHIFT_REPORT_COLUMNS])
    return Result("Shift Plan Detail Report", ["S#", *[label for label, _ in SHIFT_REPORT_COLUMNS]], numbered(rows))

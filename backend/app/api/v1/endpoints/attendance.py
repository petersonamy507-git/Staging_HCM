"""HR attendance screens: Amend Attendance, Amend Employee Shift, Attendance Repost, Attendance Close and Schedule.

Every route needs ``approve:attendance`` (HR roles). Employee filters are the organisation filters of the screens;
"--ALL--" or an empty value means no filter.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any


from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, require
from app.db.session import get_db
from app.models import AttendanceDay, AttendanceRepost, Department, Employee, ListRecord, ScheduleTemplate, ShiftOverride, User, WorkSchedule
from app.schemas.common import Page
from app.services import access, attendance as att
from app.services import audit
from app.services import punches as punches_service
from app.services import device_sync, system_log, zk_device
from app.services import upload_templates as templates
from app.services import leave as leave_service

router = APIRouter(tags=["attendance"])
HR = "approve:attendance"
APP_SOURCE = "app"


MANY = "|"  # a filter with several values picked sends them as one text, "Karachi|Lahore": any one of them matches


def picked(value: str) -> list[str]:
    """The values chosen in one filter drop-down; none means --ALL--."""
    return [item.strip() for item in value.split(MANY) if item.strip() not in ("", "--ALL--", "ALL")]


class OrgFilter:
    def __init__(
        self, country: str = "", province: str = "", city: str = "", area: str = "", vendor: str = "", station: str = "",
        department: str = "", sub_department: str = "", employee_group: str = "", employee: str = "", code: str = "",
        name: str = "", inactive: bool = False, division: str = "", grade: str = "", status: str = "", inactive_employees: str = "",
    ) -> None:
        clean = lambda value: MANY.join(picked(value))  # noqa: E731
        self.exact = {"country": clean(country), "province": clean(province), "city": clean(city), "area": clean(area), "vendor": clean(vendor),
                      "station": clean(station), "sub_department": clean(sub_department), "employee_group": clean(employee_group), "name": clean(employee),
                      "division": clean(division), "grade": clean(grade)}
        self.department, self.code, self.search, self.inactive = clean(department), clean(code), clean(name), inactive
        self.employment = clean(status)
        self.exits = False  # True where people in Employee Separation belong among the active ones (Final Settlement, Move To FnF = Yes); `inactive` lists them too
        # The In-Active Employees list of the report forms sends its two choices as text ("(blank) / --ALL--", "inactive employees"); they are not names.
        self.include = [item.strip() for item in inactive_employees.split(",") if item.strip() and item.strip().lower() not in ("(blank) / --all--", "inactive employees")]

    def single(self, column: str) -> str:
        """The value of a filter when exactly one is picked (a sheet's title names one group), else blank."""
        values = picked(self.exact.get(column, ""))
        return values[0] if len(values) == 1 else ""

    def employees(self, db: Session) -> list[Employee]:
        stmt = select(Employee)
        for column, value in self.exact.items():
            if value and column != "name":
                stmt = stmt.where(getattr(Employee, column).in_(picked(value)))
        if self.department:
            stmt = stmt.join(Department, Employee.department_id == Department.id).where(Department.name.in_(picked(self.department)))
        if self.code:
            stmt = stmt.where(Employee.code.contains(self.code))
        if self.search:
            stmt = stmt.where(Employee.name.contains(self.search))
        if self.employment:
            stmt = stmt.where(Employee.employment_status.in_(picked(self.employment)))
        # Active Employees + In-Active Employees picks: only those people (show and download).
        # When inactive=True (whole roster, e.g. separation), named leavers are still added beside actives.
        chosen = [*self.include]
        chosen.extend(picked(self.exact.get("name", "")))
        if chosen and not self.inactive:
            stmt = stmt.where(Employee.name.in_(chosen))
        elif chosen and self.inactive:
            stmt = stmt.where((Employee.account_status == "Active") | Employee.name.in_(chosen))
        elif not self.inactive:
            if self.exits:  # Employee Separation makes people Inactive at once, but their Final Settlement is still to be done
                from app.services import separation

                stmt = stmt.where((Employee.account_status == "Active") | Employee.id.in_(separation.open_exit_ids(db) or {0}))
            else:
                stmt = stmt.where(Employee.account_status == "Active")
        found = list(db.scalars(stmt.order_by(Employee.name, Employee.id)))
        if self.exits or self.inactive:
            return found  # asked for the inactive people too: somebody whose exit is filed is Inactive from that day, settlement done or not
        from app.services import separation  # imported late: the service imports this module's models only
        leaving = separation.open_exit_ids(db)  # people in Employee Separation are not among the active employees
        return [e for e in found if e.id not in leaving] if leaving else found


def _range(from_date: str, to_date: str) -> tuple[date, date]:
    start, end = leave_service.parse_day(from_date), leave_service.parse_day(to_date)
    if not start or not end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "From Date and To Date are required.")
    if end < start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "To Date cannot be before From Date.")
    if (end - start).days >= att.MAX_DAYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Choose at most {att.MAX_DAYS} days.")
    return start, end


def _details(employee: Employee) -> dict[str, str]:
    return {"country": employee.country, "province": employee.province, "city": employee.city, "area": employee.area, "vendor": employee.vendor,
            "station": employee.station, "department": employee.department.name if employee.department else "", "sub": employee.sub_department,
            "group": employee.employee_group}


# ---- Amend Attendance ---------------------------------------------------------------------------------------------


class DayRow(BaseModel):
    employee_id: int
    code: str
    name: str
    details: dict[str, str]
    day: date
    shift: str
    schedule_in: str
    schedule_out: str
    date_in: date | None
    time_in: str
    date_out: date | None
    time_out: str
    status: str
    flags: list[str]


@router.get("/attendance/days", response_model=Page[DayRow])
def list_days(
    from_date: str, to_date: str, type: str = "", scheduled: bool = False, page: int = Query(1, ge=1), size: int = Query(30, ge=1, le=200),
    org: OrgFilter = Depends(), _: User = Depends(require(HR)), db: Session = Depends(get_db),
) -> Page[DayRow]:
    start, end = _range(from_date, to_date)
    kind = "" if type in ("", "--ALL--") else type
    employees = org.employees(db)
    days = att.days_between(start, end)
    pairs = [(employee, day) for employee in employees for day in days]
    if scheduled:
        # Only days that have a shift (a shift name, OFF included) are listed: an employee with no schedule has nothing to amend, as in FlowHCM ("No Record Found").
        try:
            planned_days = att.plan(db, [employee.id for employee in employees], start, end)
        except att.RangeTooLarge as problem:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(problem)) from None
        pairs = [(employee, day) for employee, day in pairs if planned_days[(employee.id, day)].shift]
    if not kind:
        total, pairs = len(pairs), pairs[(page - 1) * size: page * size]
    ids = sorted({employee.id for employee, _ in pairs})
    table, holidays, today = att.shifts(db), leave_service.holidays(db), date.today()
    plans, punched, taken = att.plan(db, ids, start, end), att.punches(db, ids, start, end), att.leaves(db, ids, start, end)
    rows = []
    for employee, day in pairs:
        punch = punched.get((employee.id, day))
        planned = plans.get((employee.id, day))
        result = att.evaluate(day, planned, punch, holidays, taken.get((employee.id, day)), table, today, employee.station)
        if kind and result.status != kind and kind not in result.flags:
            continue
        rows.append(DayRow(
            employee_id=employee.id, code=employee.code, name=employee.name, details=_details(employee), day=day,
            shift=(planned.shift if planned else None) or "", schedule_in=result.schedule_in, schedule_out=result.schedule_out,
            date_in=punch.date_in if punch else None, time_in=punch.time_in if punch else "", date_out=punch.date_out if punch else None,
            time_out=punch.time_out if punch else "", status=result.status, flags=result.flags,
        ))
    if kind:
        total, rows = len(rows), rows[(page - 1) * size: page * size]
    return Page(items=rows, total=total, page=page, size=size)


class DayEdit(BaseModel):
    employee_id: int
    day: date
    date_in: date | None = None
    time_in: str = ""
    date_out: date | None = None
    time_out: str = ""


class DayEdits(BaseModel):
    rows: list[DayEdit] = Field(max_length=2000)


def _save_day(db: Session, edit: DayEdit, actor: User, source: str) -> None:
    for value in (edit.time_in, edit.time_out):
        if value and not att.valid_time(value):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{value} is not a valid time (HH:MM).")
    if edit.date_in and edit.date_out and edit.date_out < edit.date_in:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Date Out cannot be before Date In.")
    if edit.time_in or edit.time_out:
        try:
            att.check_punch(edit.day, edit.time_in, edit.time_out, edit.date_in, edit.date_out)
        except ValueError as problem:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{edit.day:%d-%b-%Y}: {problem}") from None
    row = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == edit.employee_id, AttendanceDay.day == edit.day))
    if not edit.time_in and not edit.time_out:
        if row:
            db.delete(row)
        return
    if row is None:
        row = AttendanceDay(employee_id=edit.employee_id, day=edit.day)
        db.add(row)
    row.date_in = (edit.date_in or edit.day) if edit.time_in else None
    row.time_in = edit.time_in
    row.date_out = (edit.date_out or edit.day) if edit.time_out else None
    row.time_out = edit.time_out
    row.source, row.modified_by = source, actor.full_name


refresh_status = att.refresh_status


@router.put("/attendance/days")
def save_days(body: DayEdits, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, int]:
    known = {row[0] for row in db.execute(select(Employee.id).where(Employee.id.in_({edit.employee_id for edit in body.rows})))}
    for edit in body.rows:
        if edit.employee_id not in known:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Employee {edit.employee_id} does not exist.")
        _save_day(db, edit, actor, "amend")
    db.flush()
    if body.rows:
        refresh_status(db, sorted(known), min(edit.day for edit in body.rows), max(edit.day for edit in body.rows))
    audit.record(db, actor, "update", "attendance_day", "", {"rows": len(body.rows)})
    db.commit()
    return {"saved": len(body.rows)}


class RegisterUpload(BaseModel):
    from_date: str
    to_date: str
    rows: list[dict[str, Any]] = Field(max_length=5000)


@router.post("/attendance/register")
def upload_register(body: RegisterUpload, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Attendance Register: one row per employee, one cell per date with P (present), P(L) (late), A (absent), H (holiday)."""
    start, end = _range(body.from_date, body.to_date)
    table = att.shifts(db)
    codes = {str(row.get("code") or "").strip() for row in body.rows}
    employees = {e.code: e for e in db.scalars(select(Employee).where(Employee.code.in_(codes)))}
    plans = att.plan(db, [e.id for e in employees.values()], start, end)
    saved, skipped = 0, []
    for row in body.rows:
        employee = employees.get(str(row.get("code") or "").strip())
        if not employee:
            skipped.append(f"Employee {row.get('code') or '(blank)'} not found")
            continue
        for raw_day, raw_code in (row.get("days") or {}).items():
            day = leave_service.parse_day(str(raw_day))
            mark = str(raw_code or "").strip().upper()
            if not day or not start <= day <= end or not mark:
                continue
            planned = plans.get((employee.id, day))
            shift = table.get((planned.shift if planned else "") or "")
            time_in, time_out = (shift.start, shift.end) if shift else ("09:00", "18:00")
            if mark == "P(L)":
                late = att._minutes(time_in) + (shift.grace if shift else att.DEFAULT_LATE_GRACE) + 15  # past the grace, so the day really is Late
                time_in = f"{late // 60 % 24:02d}:{late % 60:02d}"
            elif mark in ("A", "H"):
                time_in = time_out = ""  # A and H clear the punches
            elif mark != "P":
                skipped.append(f"({employee.code}) {day:%d-%b-%Y}: unknown mark {mark!r} (use P, P(L), A or H)")
                continue
            out_day = day if not shift or not shift.overnight else date.fromordinal(day.toordinal() + 1)
            _save_day(db, DayEdit(employee_id=employee.id, day=day, time_in=time_in, time_out=time_out, date_out=out_day if time_out else None), actor, "upload")
            saved += 1
    db.flush()
    refresh_status(db, [e.id for e in employees.values()], start, end)
    audit.record(db, actor, "upload", "attendance_register", "", {"cells": saved})
    db.commit()
    return {"saved": saved, "skipped": skipped[:20]}


class RepostIn(BaseModel):
    from_date: str
    to_date: str


class RepostOut(BaseModel):
    id: int
    from_day: date
    to_day: date
    employees: int
    reposted_by: str
    created_at: datetime


@router.post("/attendance/repost", response_model=RepostOut)
def repost(body: RepostIn, org: OrgFilter = Depends(), actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> AttendanceRepost:
    """Recalculate status and flags of the punched days in the range after schedule, shift or leave changes."""
    start, end = _range(body.from_date, body.to_date)
    employees = org.employees(db)
    refresh_status(db, [e.id for e in employees], start, end)
    row = AttendanceRepost(from_day=start, to_day=end, employees=len(employees), reposted_by=actor.email)
    db.add(row)
    db.flush()
    audit.record(db, actor, "repost", "attendance", row.id)
    db.commit()
    return row


@router.get("/attendance/reposts", response_model=list[RepostOut])
def repost_history(_: User = Depends(require(HR)), db: Session = Depends(get_db)) -> list[AttendanceRepost]:
    return list(db.scalars(select(AttendanceRepost).order_by(AttendanceRepost.id.desc()).limit(200)))


# ---- Amend Employee Shift -----------------------------------------------------------------------------------------


class ShiftRow(BaseModel):
    employee_id: int
    code: str
    name: str
    details: dict[str, str]
    day: date
    schedule_shift: str
    schedule_in: str
    schedule_out: str
    shift: str
    overridden: bool


@router.get("/attendance/shifts", response_model=Page[ShiftRow])
def list_shift_days(
    from_date: str, to_date: str, page: int = Query(1, ge=1), size: int = Query(30, ge=1, le=200),
    org: OrgFilter = Depends(), _: User = Depends(require(HR)), db: Session = Depends(get_db),
) -> Page[ShiftRow]:
    start, end = _range(from_date, to_date)
    pairs = [(employee, day) for employee in org.employees(db) for day in att.days_between(start, end)]
    chunk = pairs[(page - 1) * size: page * size]
    ids = sorted({employee.id for employee, _ in chunk})
    table, plans = att.shifts(db), att.plan(db, ids, start, end)
    rows = []
    for employee, day in chunk:
        planned = plans.get((employee.id, day)) or att.Plan(None, None)
        default = table.get(planned.default or "")
        rows.append(ShiftRow(
            employee_id=employee.id, code=employee.code, name=employee.name, details=_details(employee), day=day,
            schedule_shift=planned.default or "", schedule_in=default.start if default else "", schedule_out=default.end if default else "",
            shift=planned.shift or "", overridden=planned.overridden,
        ))
    return Page(items=rows, total=len(pairs), page=page, size=size)


class ShiftEdit(BaseModel):
    employee_id: int
    day: date
    shift: str | None = None  # None resets the day to its schedule


class ShiftEdits(BaseModel):
    rows: list[ShiftEdit] = Field(max_length=5000)


@router.put("/attendance/shifts")
def save_shift_days(body: ShiftEdits, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, int]:
    names = set(att.shifts(db)) | {att.OFF}
    for edit in body.rows:
        if edit.shift is not None and edit.shift not in names:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f'Shift "{edit.shift}" does not exist in Shift Plan.')
        att.set_override(db, edit.employee_id, edit.day, edit.shift, actor.full_name)
    db.flush()
    if body.rows:
        refresh_status(db, sorted({edit.employee_id for edit in body.rows}), min(e.day for e in body.rows), max(e.day for e in body.rows))
    audit.record(db, actor, "update", "shift_override", "", {"rows": len(body.rows)})
    db.commit()
    return {"saved": len(body.rows)}


class ShiftUpload(BaseModel):
    from_date: str
    to_date: str
    rows: list[dict[str, Any]] = Field(max_length=5000)


@router.post("/attendance/shift-upload")
def upload_shifts(body: ShiftUpload, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Amend Employee Shift Excel: one row per employee, one cell per date naming the shift (blank keeps the schedule)."""
    start, end = _range(body.from_date, body.to_date)
    names = set(att.shifts(db)) | {att.OFF}
    employees = {e.code: e for e in db.scalars(select(Employee).where(Employee.code.in_({str(r.get("code") or "").strip() for r in body.rows})))}
    saved, skipped = 0, []
    for row in body.rows:
        employee = employees.get(str(row.get("code") or "").strip())
        if not employee:
            skipped.append(f"Employee {row.get('code') or '(blank)'} not found")
            continue
        for raw_day, raw_shift in (row.get("days") or {}).items():
            day, shift = leave_service.parse_day(str(raw_day)), str(raw_shift or "").strip()
            if not day or not shift or not start <= day <= end:
                continue
            if shift not in names:
                skipped.append(f"{employee.code} {day}: shift {shift} not found")
                continue
            att.set_override(db, employee.id, day, shift, actor.full_name)
            saved += 1
    db.flush()
    refresh_status(db, [e.id for e in employees.values()], start, end)
    db.commit()
    return {"saved": saved, "skipped": skipped[:20]}


# ---- Attendance Close ---------------------------------------------------------------------------------------------


class CloseRow(BaseModel):
    employee_id: int
    code: str
    name: str
    details: dict[str, str]
    total_days: int
    scheduled_days: int
    paid_days: Decimal
    present: int
    on_holiday: int
    holidays: int
    gazetted: int
    special: int
    absent: int
    missing: int
    irregular: int
    lwp: Decimal
    lwop: Decimal
    sandwich: int
    club: int
    penalties: list[str]
    total_deduction: Decimal
    ot_weekday: Decimal
    ot_holiday: Decimal
    ot_gazetted: Decimal
    ot_special: Decimal
    ot_total: Decimal


@router.get("/attendance/close", response_model=Page[CloseRow])
def close_grid(
    year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12), page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=200),
    org: OrgFilter = Depends(), _: User = Depends(require(HR)), db: Session = Depends(get_db),
) -> Page[CloseRow]:
    employees = org.employees(db)
    chunk = employees[(page - 1) * size: page * size]
    hours = lambda minutes: (Decimal(minutes) / 60).quantize(Decimal("0.01"))  # noqa: E731
    rows = []
    for s in att.close_summary(db, chunk, year, month, date.today()):
        rows.append(CloseRow(
            employee_id=s.employee.id, code=s.employee.code, name=s.employee.name, details=_details(s.employee), total_days=s.total,
            scheduled_days=s.scheduled, paid_days=s.paid, present=s.present, on_holiday=s.on_holiday, holidays=s.holidays, gazetted=s.gazetted,
            special=s.special, absent=s.absent, missing=s.missing, irregular=s.irregular, lwp=s.lwp, lwop=s.lwop, sandwich=s.sandwich, club=s.club,
            penalties=[f"{count} {flag} {amount.normalize():f} Penalty" for flag, count, amount in s.penalties], total_deduction=s.deduction,
            ot_weekday=hours(s.ot_weekday), ot_holiday=hours(s.ot_holiday), ot_gazetted=hours(s.ot_gazetted), ot_special=Decimal(0),
            ot_total=hours(s.ot_weekday + s.ot_holiday + s.ot_gazetted),
        ))
    return Page(items=rows, total=len(employees), page=page, size=size)


# ---- Schedule -----------------------------------------------------------------------------------------------------


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    days: dict[str, str] = Field(default_factory=dict)


class ScheduleOut(BaseModel):
    id: int | None
    name: str
    year: int
    month: int
    days: dict[str, str]
    employees: int
    created_by: str = ""
    modified_by: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


def _check_days(db: Session, body: ScheduleIn) -> dict[str, str]:
    last = calendar.monthrange(body.year, body.month)[1]
    names = set(att.shifts(db)) | {att.OFF}
    days = {}
    for key, value in body.days.items():
        if not key.isdigit() or not 1 <= int(key) <= last:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Day {key} is not in the month.")
        if value:
            if value not in names:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f'Shift "{value}" does not exist in Shift Plan.')
            days[str(int(key))] = value
    return days


def _counts(db: Session, year: int, month: int, only: set[int] | None = None) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in db.scalars(select(WorkSchedule).where(WorkSchedule.year == year, WorkSchedule.month == month)):
        if only is None or row.employee_id in only:
            counts[row.schedule_name] = counts.get(row.schedule_name, 0) + 1
    return counts


@router.get("/schedules", response_model=list[ScheduleOut])
def list_schedules(
    year: int, month: int, name: str = "", country: str = "", province: str = "", city: str = "", area: str = "", vendor: str = "", station: str = "", department: str = "",
    sub_department: str = "", employee_group: str = "", employee: str = "", _: User = Depends(require(HR)), db: Session = Depends(get_db),
) -> list[ScheduleOut]:
    """The month's schedules. With organisation filters only the schedules that hold a matching employee are listed, counting just those employees."""
    scope = OrgFilter(country=country, province=province, city=city, area=area, vendor=vendor, station=station, department=department, sub_department=sub_department,
                      employee_group=employee_group, employee=employee, inactive=True)
    narrowed = any([*scope.exact.values(), scope.department])
    counts = _counts(db, year, month, {e.id for e in scope.employees(db)} if narrowed else None)
    templates = list(db.scalars(select(ScheduleTemplate).where(ScheduleTemplate.year == year, ScheduleTemplate.month == month)))
    out = [ScheduleOut(id=t.id, name=t.name, year=t.year, month=t.month, days=t.days or {}, employees=counts.get(t.name, 0), created_by=t.created_by,
                       modified_by=t.modified_by, created_at=t.created_at, updated_at=t.updated_at) for t in templates]
    known = {t.name for t in templates}
    # Schedules that exist only as imported assignments (no day plan yet) are listed too, so they can be completed.
    out += [ScheduleOut(id=None, name=label, year=year, month=month, days={}, employees=count) for label, count in counts.items() if label and label not in known]
    text = name.strip().lower()
    return sorted([item for item in out if text in item.name.lower() and (not narrowed or item.employees)], key=lambda item: item.name.lower())


def _template(db: Session, schedule_id: int) -> ScheduleTemplate:
    row = db.get(ScheduleTemplate, schedule_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Schedule not found.")
    return row


@router.post("/schedules", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
def create_schedule(body: ScheduleIn, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> ScheduleOut:
    if db.scalar(select(ScheduleTemplate).where(ScheduleTemplate.name == body.name.strip(), ScheduleTemplate.year == body.year, ScheduleTemplate.month == body.month)):
        raise HTTPException(status.HTTP_409_CONFLICT, f'Schedule "{body.name.strip()}" already exists for this month.')
    row = ScheduleTemplate(name=body.name.strip(), year=body.year, month=body.month, days=_check_days(db, body), created_by=actor.full_name)
    db.add(row)
    db.flush()
    audit.record(db, actor, "create", "schedule", row.id)
    db.commit()
    return ScheduleOut(id=row.id, name=row.name, year=row.year, month=row.month, days=row.days, employees=_counts(db, row.year, row.month).get(row.name, 0),
                       created_by=row.created_by, created_at=row.created_at, updated_at=row.updated_at)


@router.put("/schedules/{schedule_id}", response_model=ScheduleOut)
def update_schedule(schedule_id: int, body: ScheduleIn, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> ScheduleOut:
    row = _template(db, schedule_id)
    if (body.year, body.month) != (row.year, row.month):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Use Copy to move a schedule to another month.")
    new_name = body.name.strip()
    clash = db.scalar(select(ScheduleTemplate).where(ScheduleTemplate.name == new_name, ScheduleTemplate.year == row.year, ScheduleTemplate.month == row.month, ScheduleTemplate.id != row.id))
    if clash:
        raise HTTPException(status.HTTP_409_CONFLICT, f'Schedule "{new_name}" already exists for this month.')
    if new_name != row.name:
        for assignment in db.scalars(select(WorkSchedule).where(WorkSchedule.schedule_name == row.name, WorkSchedule.year == row.year, WorkSchedule.month == row.month)):
            assignment.schedule_name = new_name
    row.name, row.days, row.modified_by = new_name, _check_days(db, body), actor.full_name
    db.flush()
    _repost_month(db, row.year, row.month)
    audit.record(db, actor, "update", "schedule", row.id)
    db.commit()
    return ScheduleOut(id=row.id, name=row.name, year=row.year, month=row.month, days=row.days, employees=_counts(db, row.year, row.month).get(row.name, 0),
                       created_by=row.created_by, modified_by=row.modified_by, created_at=row.created_at, updated_at=row.updated_at)


@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(schedule_id: int, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> None:
    row = _template(db, schedule_id)
    db.execute(delete(WorkSchedule).where(WorkSchedule.schedule_name == row.name, WorkSchedule.year == row.year, WorkSchedule.month == row.month, WorkSchedule.source == APP_SOURCE))
    db.delete(row)
    audit.record(db, actor, "delete", "schedule", schedule_id)
    db.commit()


def _repost_month(db: Session, year: int, month: int, employee_ids: list[int] | None = None) -> None:
    """Recompute the stored statuses a changed schedule of this month decides: its whole pay cycle (from the 26th before) and the rest of the calendar month."""
    start, end = att.schedule_reach(db, year, month)
    ids = employee_ids if employee_ids is not None else [row[0] for row in db.execute(select(Employee.id))]
    refresh_status(db, ids, start, end)


def _assign(db: Session, employee: Employee, name: str, year: int, month: int) -> None:
    db.execute(delete(WorkSchedule).where(WorkSchedule.employee_id == employee.id, WorkSchedule.year == year, WorkSchedule.month == month))
    db.add(WorkSchedule(
        employee_code=employee.code, employee_id=employee.id, employee_name=employee.name, station=employee.station,
        department=employee.department.name if employee.department else "", employee_group=employee.employee_group, designation=employee.designation,
        source=APP_SOURCE, schedule_name=name, month=month, year=year,
    ))


@router.get("/schedules/{schedule_id}/employees", response_model=list[int])
def schedule_employees(schedule_id: int, _: User = Depends(require(HR)), db: Session = Depends(get_db)) -> list[int]:
    row = _template(db, schedule_id)
    stmt = select(WorkSchedule.employee_id).where(WorkSchedule.schedule_name == row.name, WorkSchedule.year == row.year, WorkSchedule.month == row.month)
    return sorted(value for (value,) in db.execute(stmt) if value)


class Assignment(BaseModel):
    employee_ids: list[int] = Field(max_length=10000)


@router.put("/schedules/{schedule_id}/employees", response_model=list[int])
def assign_employees(schedule_id: int, body: Assignment, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> list[int]:
    """The employees on this schedule for its month; each moves off any other schedule of that month."""
    row = _template(db, schedule_id)
    wanted = set(body.employee_ids)
    current = schedule_employees(schedule_id, actor, db)
    for employee_id in set(current) - wanted:
        db.execute(delete(WorkSchedule).where(WorkSchedule.employee_id == employee_id, WorkSchedule.year == row.year, WorkSchedule.month == row.month, WorkSchedule.schedule_name == row.name))
    for employee in db.scalars(select(Employee).where(Employee.id.in_(wanted - set(current)))):
        _assign(db, employee, row.name, row.year, row.month)
    db.flush()
    _repost_month(db, row.year, row.month, sorted(wanted | set(current)))
    audit.record(db, actor, "assign", "schedule", row.id, {"employees": len(wanted)})
    db.commit()
    return schedule_employees(schedule_id, actor, db)


class CopyIn(BaseModel):
    from_year: int
    from_month: int = Field(ge=1, le=12)
    to_year: int
    to_month: int = Field(ge=1, le=12)


@router.post("/schedules/copy")
def copy_month(body: CopyIn, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, int]:
    """Copy <Month Year>: the schedules of the source month (and who is on them) into the target month, by day number."""
    last = calendar.monthrange(body.to_year, body.to_month)[1]
    copied = 0
    for source in db.scalars(select(ScheduleTemplate).where(ScheduleTemplate.year == body.from_year, ScheduleTemplate.month == body.from_month)):
        days = {key: value for key, value in (source.days or {}).items() if int(key) <= last}
        target = db.scalar(select(ScheduleTemplate).where(ScheduleTemplate.name == source.name, ScheduleTemplate.year == body.to_year, ScheduleTemplate.month == body.to_month))
        if target:
            target.days, target.modified_by = days, actor.full_name
        else:
            db.add(ScheduleTemplate(name=source.name, year=body.to_year, month=body.to_month, days=days, created_by=actor.full_name))
        copied += 1
    assigned = 0
    for row in list(db.scalars(select(WorkSchedule).where(WorkSchedule.year == body.from_year, WorkSchedule.month == body.from_month))):
        employee = db.get(Employee, row.employee_id) if row.employee_id else None
        if employee:
            _assign(db, employee, row.schedule_name, body.to_year, body.to_month)
            assigned += 1
    db.flush()
    _repost_month(db, body.to_year, body.to_month)
    audit.record(db, actor, "copy", "schedule", f"{body.from_year}-{body.from_month}>{body.to_year}-{body.to_month}")
    db.commit()
    return {"schedules": copied, "employees": assigned}


class UnscheduledUpload(BaseModel):
    year: int
    month: int = Field(ge=1, le=12)
    rows: list[dict[str, str]] = Field(max_length=10000)


class DevicePunch(BaseModel):
    punch_code: str = Field(min_length=1, max_length=40)
    timestamp: str = Field(min_length=8, max_length=30)


class DevicePunches(BaseModel):
    punches: list[DevicePunch] = Field(max_length=5000)


def _save_punches(db: Session, punches: list[tuple[str, datetime]], by: str, device: str = "") -> dict[str, Any]:
    result = punches_service.ingest(db, punches, by, device)
    ids = result.pop("ids")
    if ids and result["from"] and result["to"]:
        refresh_status(db, ids, result["from"], result["to"])
    result["from"], result["to"] = (result["from"].isoformat() if result["from"] else None), (result["to"].isoformat() if result["to"] else None)
    return result


@router.post("/attendance/device-punches")
def device_punches(body: DevicePunches, request: Request, x_device_key: str = Header(default=""), db: Session = Depends(get_db)) -> dict[str, Any]:
    """A biometric device (or its bridge) pushes raw punches, authenticated by the device key from Biometric Device Settings.
    An address that sends too many wrong keys is refused for a while (429), so the key cannot be guessed at speed."""
    address = system_log.client_ip(request) or "unknown"
    wait = punches_service.wrong_key_blocked(address)
    if wait:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong device keys. Try again later.", headers={"Retry-After": str(wait)})
    if not punches_service.device_key_matches(db, x_device_key):
        punches_service.wrong_key_seen(address)
        audit.record(db, None, "device_key_refused", "attendance", "", {"punches": len(body.punches), "address": address})  # somebody guessing the key leaves a line to find
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown device key.")
    latest = datetime.now() + timedelta(days=1)  # the same sanity window as a device read: no punch from the year 2000 or from next month
    parsed = [(item.punch_code, stamp) for item in body.punches if (stamp := punches_service.parse_time(item.timestamp)) and device_sync.EARLIEST <= stamp <= latest]
    result = _save_punches(db, parsed, "Biometric device")
    result["ignored"] = len(body.punches) - len(parsed)
    audit.record(db, None, "device_punches", "attendance", "", {key: value for key, value in result.items() if key != "unknown_codes"})
    db.commit()
    return result


@router.post("/attendance/device-punches/upload")
async def upload_device_log(file: UploadFile, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """HR uploads a device export: tab or comma separated lines of "punch code, date time" (.txt, .dat, .csv) or an .xlsx with the same two columns."""
    content = await file.read(templates.MAX_BYTES + 1)
    name = (file.filename or "").lower()
    try:
        if name.endswith((".xlsx", ".xlsm")):
            text = chr(10).join(",".join(row[:2]) for row in templates.read_table(name, content))
        elif name.endswith((".txt", ".dat", ".csv", ".log")):
            if len(content) > templates.MAX_BYTES:
                raise templates.UploadError("The file is larger than 8 MB.")
            text = templates.text_of(content)
        else:
            raise templates.UploadError("Upload the device log as a .txt, .dat, .csv or .xlsx file.")
    except templates.UploadError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from None
    parsed = punches_service.parse_log(text)
    if not parsed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No punches found. Each line needs a punch code and a date and time.")
    result = _save_punches(db, parsed, actor.full_name)
    audit.record(db, actor, "device_log", "attendance", "", {key: value for key, value in result.items() if key != "unknown_codes"})
    db.commit()
    return result


DEVICE_SCREEN = "org-biometric-device"


class DeviceSync(BaseModel):
    record_id: int


@router.post("/attendance/devices/sync")
def sync_device(body: DeviceSync, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Read the punches stored in one device of Biometric Device Settings > Manage Devices and save them as attendance (same rules as a log upload)."""
    row = db.get(ListRecord, body.record_id)
    if not row or row.screen != DEVICE_SCREEN or row.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Device not found.")
    try:
        result = device_sync.sync_row(db, row, _save_punches, actor.full_name)
    except zk_device.DeviceError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from None
    audit.record(db, actor, "device_sync", "attendance", row.id, {key: value for key, value in result.items() if key != "unknown_codes"})
    db.commit()
    return result


class DeviceStatus(BaseModel):
    record_ids: list[int] = Field(default_factory=list, max_length=200)


@router.post("/attendance/devices/status")
def device_status(body: DeviceStatus, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Whether the devices of Manage Devices answer right now (all of them, or the ones named): {"items": {"<id>": {"connected": true, "serial": ..., "device_time": ..., "users": ..., "records": ...}}}."""
    rows = [row for row in device_sync.device_rows(db) if not body.record_ids or row.id in body.record_ids]
    return {"items": {str(key): value for key, value in device_sync.check_rows(rows).items()}}


@router.post("/attendance/devices/set-time")
def set_device_time(body: DeviceSync, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, str]:
    """Set a device's clock to this server's time."""
    row = db.get(ListRecord, body.record_id)
    if not row or row.screen != DEVICE_SCREEN or row.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Device not found.")
    try:
        when = device_sync.with_each_address(row, zk_device.set_clock)
    except zk_device.DeviceError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from None
    audit.record(db, actor, "device_set_time", "attendance", row.id, {"time": when.isoformat(timespec="seconds")})
    db.commit()
    return {"time": when.strftime("%Y-%m-%d %H:%M:%S")}


@router.get("/attendance/device-key")
def get_device_key(actor: User = Depends(require("write:setting")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Whether a device key exists and its last four characters. The key itself is never sent again: only its hash is stored (see the POST below)."""
    state = punches_service.device_key_status(db)
    db.commit()  # a key an earlier version stored in plain text has just been replaced by its hash
    return {**state, "path": "/api/v1/attendance/device-punches"}


@router.post("/attendance/device-key/rotate")
def rotate_device_key(actor: User = Depends(require("write:setting")), db: Session = Depends(get_db)) -> dict[str, str]:
    """Create or replace the device key and show it this once (every device must then be given the new one). A change of state is never a GET."""
    key = punches_service.new_device_key(db)
    audit.record(db, actor, "rotate_device_key", "attendance", "")
    db.commit()
    return {"key": key, "hint": key[-4:], "path": "/api/v1/attendance/device-punches"}


@router.get("/attendance/shift-of")
def shift_of(employee_id: int, day: str, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, str]:
    """The shift an employee is planned for on a day ("Current Shift" on a Shift Request). Your own, or anyone's for HR."""
    if actor.employee_id != employee_id and not access.allows(actor, "approve:request"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only look up your own shift.")
    when = leave_service.parse_day(day)
    if not when:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a valid date.")
    planned = att.plan(db, [employee_id], when, when).get((employee_id, when))
    return {"shift": (planned.shift if planned else None) or ""}


@router.get("/attendance/day-times")
def day_times(employee_id: int, day: str, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, str]:
    """The sign-in and sign-out the system holds for one day (the Attendance Request form fills and locks them). Your own, or anyone's for HR."""
    if actor.employee_id != employee_id and not access.allows(actor, HR) and not access.allows(actor, "approve:request"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only look up your own attendance.")
    when = leave_service.parse_day(day)
    if not when:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a valid date.")
    punch = att.punches(db, [employee_id], when, when).get((employee_id, when))
    return {"date_in": punch.date_in.isoformat() if punch and punch.date_in else "", "time_in": (punch.time_in if punch else "") or "",
            "date_out": punch.date_out.isoformat() if punch and punch.date_out else "", "time_out": (punch.time_out if punch else "") or ""}


@router.get("/schedules/unscheduled", response_model=list[dict[str, str]])
def unscheduled(year: int, month: int, _: User = Depends(require(HR)), db: Session = Depends(get_db)) -> list[dict[str, str]]:
    """Active employees without a schedule in the month ("Download <Month> UnSchedule Employees")."""
    scheduled = {row[0] for row in db.execute(select(WorkSchedule.employee_id).where(WorkSchedule.year == year, WorkSchedule.month == month))}
    stmt = select(Employee).where(Employee.account_status == "Active").order_by(Employee.name)
    return [{"EmployeeCode": e.code, "EmployeeName": e.name, "ScheduleName": ""} for e in db.scalars(stmt) if e.id not in scheduled]


@router.get("/schedules/unscheduled/file")
def unscheduled_file(year: int, month: int, _: User = Depends(require(HR)), db: Session = Depends(get_db)) -> Response:
    """The same list as the UnScheduleEmployee workbook, ready to fill in the ScheduleName column and upload."""
    people = unscheduled(year, month, _, db)
    content, name = templates.build_grid("unschedule-employee", date(year, month, 1), date(year, month, 1), [(row["EmployeeCode"], row["EmployeeName"], "") for row in people] or None)
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/schedules/upload")
def upload_unscheduled(body: UnscheduledUpload, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    names = {t.name for t in db.scalars(select(ScheduleTemplate).where(ScheduleTemplate.year == body.year, ScheduleTemplate.month == body.month))}
    employees = {e.code: e for e in db.scalars(select(Employee).where(Employee.code.in_({r.get("EmployeeCode", "").strip() for r in body.rows})))}
    saved, skipped = 0, []
    for line, row in enumerate(body.rows, start=2):
        employee, name = employees.get(row.get("EmployeeCode", "").strip()), row.get("ScheduleName", "").strip()
        if not name:
            continue
        if not employee:
            skipped.append(f"Row {line}: employee {row.get('EmployeeCode') or '(blank)'} not found")
        elif name not in names:
            skipped.append(f'Row {line}: schedule "{name}" does not exist for this month')
        else:
            _assign(db, employee, name, body.year, body.month)
            saved += 1
    db.flush()
    _repost_month(db, body.year, body.month, [e.id for e in employees.values()])
    audit.record(db, actor, "upload", "schedule", f"{body.year}-{body.month}", {"rows": saved})
    db.commit()
    return {"saved": saved, "skipped": skipped[:20]}


@router.get("/schedules/roster")
def schedule_roster(year: int, month: int, name: str, _: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """The popup under a schedule's Employees count: who is on the schedule this month and who has no schedule at all (active employees only)."""
    scheduled = {row[0] for row in db.execute(select(WorkSchedule.employee_id).where(WorkSchedule.year == year, WorkSchedule.month == month))}
    on_it = {row[0] for row in db.execute(select(WorkSchedule.employee_id).where(WorkSchedule.year == year, WorkSchedule.month == month, WorkSchedule.schedule_name == name))}

    def person(e: Employee) -> dict[str, Any]:
        return {"id": e.id, "code": e.code, "name": e.name, "designation": e.designation or "", "department": e.department.name if e.department else ""}

    members = [person(e) for e in db.scalars(select(Employee).where(Employee.id.in_(on_it)).order_by(Employee.name))] if on_it else []
    free = [person(e) for e in db.scalars(select(Employee).where(Employee.account_status == "Active").order_by(Employee.name)) if e.id not in scheduled]
    return {"members": members, "unscheduled": free}


class RosterIn(BaseModel):
    year: int
    month: int = Field(ge=1, le=12)
    name: str
    employee_ids: list[int] = Field(max_length=10000)
    also_months: list[str] = Field(default_factory=list, max_length=24)  # Set Shift only: "YYYY-MM" months that get the same shift for the same people


def _set_on_schedule(db: Session, name: str, year: int, month: int, employee_ids: list[int]) -> int | None:
    """Put the chosen active employees who have no schedule in that month on the schedule `name`; None when no schedule of that name exists in the month."""
    exists = db.scalar(select(ScheduleTemplate.id).where(ScheduleTemplate.name == name, ScheduleTemplate.year == year, ScheduleTemplate.month == month))
    on_import = db.scalar(select(WorkSchedule.id).where(WorkSchedule.schedule_name == name, WorkSchedule.year == year, WorkSchedule.month == month).limit(1))
    if not name or not (exists or on_import):
        return None
    taken = {row[0] for row in db.execute(select(WorkSchedule.employee_id).where(WorkSchedule.year == year, WorkSchedule.month == month))}
    saved = 0
    for employee in db.scalars(select(Employee).where(Employee.id.in_(set(employee_ids)), Employee.account_status == "Active")):
        if employee.id in taken:
            continue
        _assign(db, employee, name, year, month)
        saved += 1
    db.flush()
    _repost_month(db, year, month, employee_ids)
    return saved


@router.post("/schedules/roster")
def set_roster_shift(body: RosterIn, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Set Shift in the roster popup: put the chosen unscheduled employees on this schedule, and on the schedule of the same name in each extra month asked for.
    Anyone who already has a schedule in a month is left alone there; a month with no schedule of that name is reported in `missing`."""
    name = body.name.strip()
    saved = _set_on_schedule(db, name, body.year, body.month, body.employee_ids)
    if saved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Schedule not found.")
    also: list[dict[str, Any]] = []
    missing: list[str] = []
    seen = {(body.year, body.month)}
    for text in body.also_months:
        try:
            year, month = (int(part) for part in text.split("-"))
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Month {text!r} must be YYYY-MM.")
        if not 1 <= month <= 12 or (year, month) in seen:
            continue
        seen.add((year, month))
        done = _set_on_schedule(db, name, year, month, body.employee_ids)
        if done is None:
            missing.append(text)
        else:
            also.append({"month": text, "saved": done})
    audit.record(db, actor, "assign", "schedule", f"{body.year}-{body.month}:{name}", {"employees": saved, "also": also, "missing": missing})
    db.commit()
    return {"saved": saved, "also": also, "missing": missing}


@router.post("/schedules/roster/unschedule")
def unschedule_from_roster(body: RosterIn, actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, int]:
    """Unschedule in the roster popup: take the chosen employees off this schedule for the month, so they have no shift and show as unscheduled again."""
    name = body.name.strip()
    stmt = select(WorkSchedule).where(WorkSchedule.schedule_name == name, WorkSchedule.year == body.year, WorkSchedule.month == body.month, WorkSchedule.employee_id.in_(set(body.employee_ids)))
    rows = list(db.scalars(stmt))
    for row in rows:
        db.delete(row)
    db.flush()
    _repost_month(db, body.year, body.month, [row.employee_id for row in rows])
    audit.record(db, actor, "unassign", "schedule", f"{body.year}-{body.month}:{name}", {"employees": len(rows)})
    db.commit()
    return {"removed": len(rows)}

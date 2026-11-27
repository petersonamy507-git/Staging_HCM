"""HR Assistant, the tools it may run: an explicit allowlist, each one for the signed-in person only.

Rules (the model can neither change nor extend them):
- ``TOOLS`` is the whole list. A tool has a ``verb:resource`` permission that is checked here, on every call, with ``access.allows``; the role of the
  login is never read. Parameters are pydantic models that forbid extra fields, so there is no field through which another employee, a role or an
  id could be named: the employee is always the one linked to the login (``_me``).
- Read tools reuse the existing services (dashboard attendance, leave summary, holiday calendar, request rows). Nothing here writes to the database
  directly and nothing here runs SQL text.
- The three write tools (leave, missing attendance, absence) file a request through the same ``validate_request`` and ``create_request`` as the
  forms (``endpoints/requests.py``): the same checks, duplicate guard, approval route, notification and audit. ``prepare`` validates without saving;
  ``submit`` saves, and records ``chatActionId`` on the request so a retry or a timeout can never file it twice.
- Which request screen is which: a leave is ``leave-request``; a missing punch is ``attendance-request`` (Attendance Request); an absence is
  ``exemption-request`` with Flag Type "Absent" (Exemption Request, the screen the Attendance dashboard counts as "Exempted Absent Employees").
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Callable, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, ListRecord, User
from app.services import access, attendance as att, leave, request_who
from app.services import chat_nlu

LEAVE_SCREEN, ATTENDANCE_SCREEN, ABSENCE_SCREEN = "leave-request", "attendance-request", "exemption-request"
HOLIDAYS = "gazettedHolidays"
LEAVE_TYPES = "catalog-leave-type"
LIVE = {"Pending", "Approved", "Forcefully Approved"}  # leave in these states blocks another leave on the same days


class ToolRefusal(Exception):
    """The tool will not run (not allowed, not valid, nothing to show). The message is written for the person and is safe to show."""


class NotAllowed(ToolRefusal):
    pass


@dataclass
class ToolResult:
    text: str
    rows: list[tuple[str, str]] = field(default_factory=list)
    table: tuple[str, list[str], list[list[str]]] | None = None
    nav: list[str] = field(default_factory=list)  # keys of chat_nav.TARGETS to offer


@dataclass
class Prepared:
    tool: str
    screen: str
    data: dict[str, Any]  # validated, ready for create_request
    title: str
    rows: list[tuple[str, str]]
    warnings: list[str]
    digest: str


@dataclass
class Submitted:
    row_id: int
    screen: str
    status: str
    reference: str
    route: str
    reused: bool = False  # found by its action id instead of created now


# ---------------------------------------------------------------------------------------------------------------- parameters

class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoParams(_P):
    pass


class AttendanceQuery(_P):
    month: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    day: date | None = None


class HistoryQuery(_P):
    month: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")


class LeaveBalanceQuery(_P):
    leave_type: str | None = Field(default=None, max_length=60)


class RequestsQuery(_P):
    status: Literal["Pending", "Approved", "Rejected", "Cancelled"] | None = None
    limit: int = Field(default=10, ge=1, le=20)


class NavQuery(_P):
    target: Literal["attendance", "attendance_request", "absence_request", "leave_request", "profile", "holidays", "letters", "help_desk"]


class LeaveParams(_P):
    leave_type: str = Field(min_length=1, max_length=60)
    from_date: date
    to_date: date
    duration: Literal["Full Day", "Half Day", "Quarter Day"] = "Full Day"
    reason: str = Field(min_length=3, max_length=chat_nlu.MAX_REASON)


class MissingAttendanceParams(_P):
    day: date
    in_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    out_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    out_next_day: bool = False
    reason: str = Field(min_length=3, max_length=chat_nlu.MAX_REASON)


class AbsenceParams(_P):
    day: date
    reason: str = Field(default="", max_length=chat_nlu.MAX_REASON)


# ---------------------------------------------------------------------------------------------------------------- helpers

def _me(db: Session, user: User) -> Employee:
    me = db.get(Employee, user.employee_id) if user.employee_id else None
    if me is None:
        raise ToolRefusal("Your login is not linked to an employee record, so I can't look up your own details. Please ask HR to link it.")
    return me


def _show(day: date | None) -> str:
    return f"{day:%a} {day.day} {day:%b %Y}" if day else "--"


def _clock(value: str) -> str:
    return datetime.strptime(value, "%H:%M").strftime("%I:%M %p").lstrip("0") if value else "--"


def _num(value: Decimal) -> str:
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def leave_type_names(db: Session) -> list[str]:
    """The leave types of Leave Settings (the options the Leave Request form offers)."""
    rows = db.scalars(select(ListRecord).where(ListRecord.screen == leave.LEAVE_TYPE_SCREEN, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id))
    return [str(row.cells[0]).strip() for row in rows if row.status != "Inactive" and isinstance(row.cells, list) and row.cells and str(row.cells[0]).strip()]


def own_requests(db: Session, user: User, me: Employee, screen: str) -> list[ListRecord]:
    """The rows of one request screen that are FOR the signed-in person, newest first. A request the login filed for somebody else (an approver may) is not theirs."""
    rows = db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{screen}", ListRecord.is_deleted.is_(False)).order_by(ListRecord.id.desc()))
    mine = []
    for row in rows:
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        subject = data.get("employeeId")
        if str(subject) == str(me.id) or (subject in (None, "") and data.get("requesterId") == user.id):
            mine.append(row)
    return mine


def day_status(db: Session, me: Employee, day: date) -> tuple[str, str, str, str]:
    """(status, flags, time in, time out) of one day, worked out as the dashboards do (a day after the last loaded attendance is "No Data")."""
    today = chat_nlu.today()
    table, holidays = att.shifts(db), leave.holidays(db)
    plans, punched, taken = att.plan(db, [me.id], day, day), att.punches(db, [me.id], day, day), att.leaves(db, [me.id], day, day)
    punch = punched.get((me.id, day))
    result = att.evaluate(day, plans.get((me.id, day)), punch, holidays, taken.get((me.id, day)), table, today, me.station)
    loaded = att.data_through(db, today)
    status = result.status
    if loaded and day > loaded and not punch:
        status = "No Data"
    return status, ", ".join(result.flags), punch.time_in if punch else "", punch.time_out if punch else ""


def planned_overnight(db: Session, me: Employee, day: date) -> bool:
    plan = att.plan(db, [me.id], day, day).get((me.id, day))
    shift = att.shifts(db).get(plan.shift) if plan and plan.shift else None
    return bool(shift and shift.overnight)


def _check_permission(user: User, permission: str) -> None:
    if not access.allows(user, permission):
        raise NotAllowed("This needs permissions your account does not have.")


# ---------------------------------------------------------------------------------------------------------------- read tools

def get_my_attendance(db: Session, user: User, p: AttendanceQuery) -> ToolResult:
    me = _me(db, user)
    if p.day:
        status, flags, time_in, time_out = day_status(db, me, p.day)
        rows = [("Date", _show(p.day)), ("Status", status or "No schedule"), ("In", _clock(time_in)), ("Out", _clock(time_out))]
        if flags:
            rows.append(("Flags", flags))
        return ToolResult(f"Here is your attendance for {_show(p.day)}.", rows, nav=["attendance"])
    from app.services import dashboard, reports as report_service

    try:
        overview = dashboard.ess_overview(db, user, p.month)
    except report_service.ReportError as problem:
        raise ToolRefusal(str(problem)) from None
    if not overview.get("days"):
        raise ToolRefusal("I couldn't find attendance for you yet.")
    note = f" Attendance is loaded up to {overview['data_through']}." if overview.get("data_through") else ""
    rows = [(str(label), str(value)) for label, value in overview["summary"]]
    missing = overview.get("missing") or []
    result = ToolResult(f"Your attendance for {overview['month_label']}.{note}", rows, nav=["attendance"])
    if missing:
        result.table = ("Days that need attention", ["Date", "Status", "In", "Out"], [[m[0], m[1], m[2], m[3]] for m in missing[:12]])
    return result


def get_my_attendance_history(db: Session, user: User, p: HistoryQuery) -> ToolResult:
    me = _me(db, user)
    from app.services import dashboard, reports as report_service

    month = p.month or (chat_nlu.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    try:
        overview = dashboard.ess_overview(db, user, month)
    except report_service.ReportError as problem:
        raise ToolRefusal(str(problem)) from None
    days = [d for d in overview.get("days", []) if d["status"] not in ("", "Present", "Holiday", "Gazetted Holiday", "Present On Holiday")]
    rows = [(str(label), str(value)) for label, value in overview["summary"]]
    result = ToolResult(f"Your attendance history for {overview['month_label']}.", rows, nav=["attendance"])
    if days:
        result.table = ("Days other than present", ["Date", "Status", "In", "Out"],
                        [[f"{d['weekday']} {d['day']} {d['month']}", d["status"], _clock(d["in"]), _clock(d["out"])] for d in days[:20]])
    del me
    return result


def get_my_leave_balance(db: Session, user: User, p: LeaveBalanceQuery) -> ToolResult:
    me = _me(db, user)
    lines = leave.summary(db, me.id, chat_nlu.today())
    if p.leave_type:
        wanted, _ = chat_nlu.match_leave_type(p.leave_type, [line.leave_type for line in lines])
        lines = [line for line in lines if line.leave_type == wanted] if wanted else lines
    if not lines:
        return ToolResult("There is no leave quota loaded for you yet. Please ask HR.", nav=["leave_request"])
    table = ("Leave balance", ["Leave Type", "Entitled", "Taken", "Pending", "Available"],
             [[line.leave_type, _num(line.entitled + line.carried_over + line.compensatory), _num(line.taken), _num(line.pending), _num(line.available)] for line in lines])
    return ToolResult("Here is your leave balance. Available = entitled minus taken and pending.", table=table, nav=["leave_request"])


def _request_route(data: dict) -> str:
    route = [step for step in data.get("route") or [] if isinstance(step, dict)]
    level = data.get("level", 0)
    if data.get("status") != "Pending":
        return ""
    if not route:
        return "HR"
    step = route[level] if isinstance(level, int) and level < len(route) else route[-1]
    return str(step.get("name") or step.get("title") or "")


def _requests_table(db: Session, user: User, screen: str, status: str | None, limit: int, columns: list[str], cells: Callable[[ListRecord, dict, dict], list[str]]) -> ToolResult:
    me = _me(db, user)
    rows = own_requests(db, user, me, screen)
    if status:
        rows = [row for row in rows if (row.status == status or (status == "Approved" and row.status == "Forcefully Approved"))]
    if not rows:
        return ToolResult(f"You have no {status.lower() + ' ' if status else ''}requests of this kind.")
    shown = rows[:limit]
    table = [cells(row, row.cells[0], (row.cells[0].get("values") or {})) for row in shown]
    more = f" Showing the latest {len(shown)} of {len(rows)}." if len(rows) > len(shown) else ""
    return ToolResult(f"You have {len(rows)} {status.lower() + ' ' if status else ''}request(s).{more}", table=("Your requests", columns, table))


def get_my_leave_requests(db: Session, user: User, p: RequestsQuery) -> ToolResult:
    def cells(row: ListRecord, data: dict, v: dict) -> list[str]:
        period = _show(leave.parse_day(v.get("FromDate"))) + ("" if v.get("FromDate") == v.get("ToDate") else f" to {_show(leave.parse_day(v.get('ToDate')))}")
        waiting = _request_route(data)
        return [f"#{row.id}", str(v.get("LeaveType") or "--"), period, str(v.get("Days") or "--"), row.status + (f" (with {waiting})" if waiting else "")]

    result = _requests_table(db, user, LEAVE_SCREEN, p.status, p.limit, ["Request", "Type", "Dates", "Days", "Status"], cells)
    result.nav = ["leave_request"]
    return result


def get_my_attendance_requests(db: Session, user: User, p: RequestsQuery) -> ToolResult:
    def cells(row: ListRecord, data: dict, v: dict) -> list[str]:
        waiting = _request_route(data)
        return [f"#{row.id}", _show(leave.parse_day(v.get("AttendanceDate"))), f"{_clock(str(v.get('InTime') or ''))} - {_clock(str(v.get('OutTime') or ''))}", row.status + (f" (with {waiting})" if waiting else "")]

    result = _requests_table(db, user, ATTENDANCE_SCREEN, p.status, p.limit, ["Request", "Date", "In - Out", "Status"], cells)
    result.nav = ["attendance_request"]
    return result


def get_my_absence_requests(db: Session, user: User, p: RequestsQuery) -> ToolResult:
    def cells(row: ListRecord, data: dict, v: dict) -> list[str]:
        waiting = _request_route(data)
        return [f"#{row.id}", _show(leave.parse_day(v.get("Date"))), str(v.get("FlagType") or "--"), row.status + (f" (with {waiting})" if waiting else "")]

    result = _requests_table(db, user, ABSENCE_SCREEN, p.status, p.limit, ["Request", "Date", "Flag", "Status"], cells)
    result.nav = ["absence_request"]
    return result


def get_my_profile(db: Session, user: User, p: NoParams) -> ToolResult:
    me = _me(db, user)
    joined = leave.parse_day(me.joining_date)
    manager = (me.reports_to or "").rsplit("(", 1)[0].strip() or "--"
    rows = [
        ("Name", me.name), ("Employee code", me.code), ("Designation", me.designation or "--"), ("Department", me.department.name if me.department else "--"),
        ("Station", me.station or "--"), ("Reports to", manager), ("Employment status", me.employment_status or "--"),
        ("Joining date", f"{joined:%d %b %Y}" if joined else (me.joining_date or "--")), ("Work email", me.username or "--"),
    ]
    return ToolResult("Here are your profile details. Personal and bank details are not shown in chat.", rows, nav=["profile"])


def get_my_holidays(db: Session, user: User, p: NoParams) -> ToolResult:
    me = _me(db, user)
    today = chat_nlu.today()
    upcoming: list[tuple[date, str]] = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == HOLIDAYS, ListRecord.is_deleted.is_(False))):
        if row.status == "Inactive" or not isinstance(row.cells, list) or len(row.cells) < 2:
            continue
        day = leave.parse_day(str(row.cells[1]))
        if not day or day < today:
            continue
        calendar = leave.HolidayCalendar()
        calendar.add_holiday(day, str(row.cells[2]) if len(row.cells) > 2 else "")
        if day in calendar.for_station(me.station):
            upcoming.append((day, str(row.cells[0])))
    upcoming.sort()
    if not upcoming:
        return ToolResult("No upcoming gazetted holidays are listed for your station.", nav=["holidays"])
    return ToolResult("Your upcoming gazetted holidays.", table=("Upcoming holidays", ["Date", "Holiday"], [[_show(d), name] for d, name in upcoming[:8]]), nav=["holidays"])


def navigate_to_employee_page(db: Session, user: User, p: NavQuery) -> ToolResult:
    return ToolResult("", nav=[p.target])


# ---------------------------------------------------------------------------------------------------------------- write tools: prepare

def _validated(db: Session, user: User, screen: str, data: dict) -> dict:
    from app.api.v1.endpoints import requests as endpoint

    try:
        return endpoint.validate_request(db, user, screen, data)
    except HTTPException as problem:
        detail = problem.detail if isinstance(problem.detail, str) else "The request is not valid."
        if problem.status_code in (401, 403):
            raise NotAllowed("This needs permissions your account does not have.") from None
        raise ToolRefusal(detail) from None


def digest_of(user: User, tool: str, screen: str, values: dict) -> str:
    canonical = json.dumps({"user": user.id, "tool": tool, "screen": screen, "values": values}, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _base(me: Employee, values: dict) -> dict:
    return {"employeeId": me.id, **request_who.describe(me), "values": values}


def prepare_leave(db: Session, user: User, p: LeaveParams) -> Prepared:
    _check_permission(user, "write:request")
    me = _me(db, user)
    names = leave_type_names(db)
    canonical = next((name for name in names if name.lower() == p.leave_type.strip().lower()), None)
    if canonical is None:
        raise ToolRefusal(f"\"{p.leave_type}\" is not one of the leave types. The types are: {', '.join(names)}.")
    if p.to_date < p.from_date:
        raise ToolRefusal("The end date cannot be before the start date.")
    if p.from_date < chat_nlu.today() - timedelta(days=60):
        raise ToolRefusal("That date is too far in the past for a leave request here. Please contact HR.")
    values = {"LeaveType": canonical, "Duration": p.duration, "FromDate": p.from_date.isoformat(), "ToDate": p.to_date.isoformat(), "Reason": p.reason}
    data = _validated(db, user, LEAVE_SCREEN, _base(me, values))
    values = data["values"]  # now with the working days the rules counted
    for row in own_requests(db, user, me, LEAVE_SCREEN):
        other = row.cells[0].get("values") or {}
        start, end = leave.parse_day(other.get("FromDate")), leave.parse_day(other.get("ToDate"))
        if row.status in LIVE and start and end and start <= p.to_date and p.from_date <= end:
            raise ToolRefusal(f"You already have a leave request (#{row.id}, {row.status}) for {_show(start)} to {_show(end)} that overlaps these dates.")
    days = Decimal(str(values.get("Days") or 0))
    line = next((item for item in leave.summary(db, me.id, p.from_date) if item.leave_type == canonical), None)
    rows = [("Leave type", canonical), ("From", _show(p.from_date)), ("To", _show(p.to_date)), ("Duration", p.duration), ("Working days", _num(days)), ("Reason", p.reason)]
    if line is not None:
        rows.append(("Balance", f"{_num(line.available)} available now, {_num(line.available - days)} after this request"))
    return Prepared("create_my_leave_request", LEAVE_SCREEN, data, "Leave request", rows, [], digest_of(user, "create_my_leave_request", LEAVE_SCREEN, values))


def prepare_missing_attendance(db: Session, user: User, p: MissingAttendanceParams) -> Prepared:
    _check_permission(user, "write:request")
    me = _me(db, user)
    if p.day > chat_nlu.today():
        raise ToolRefusal("Attendance cannot be recorded for a future date.")
    out_day = p.day + timedelta(days=1) if p.out_next_day else p.day
    values = {
        "AttendanceDate": p.day.isoformat(), "InDate": p.day.isoformat(), "InTime": p.in_time, "OutDate": out_day.isoformat(), "OutTime": p.out_time,
        "AttendanceType": "Other", "Reason": p.reason,
    }
    data = _validated(db, user, ATTENDANCE_SCREEN, _base(me, values))
    warnings = []
    status, _flags, time_in, time_out = day_status(db, me, p.day)
    if status in ("Present", "Present On Holiday") and time_in and time_out:
        warnings.append(f"Your attendance for that day already shows In {_clock(time_in)} and Out {_clock(time_out)}. This request will replace those times if it is approved.")
    elif status in ("Leave", "Half Day Leave", "Quarter Day Leave", "Holiday", "Gazetted Holiday"):
        warnings.append(f"That day is recorded as {status}.")
    rows = [("Attendance date", _show(p.day)), ("In", f"{_show(p.day)}, {_clock(p.in_time)}"), ("Out", f"{_show(out_day)}, {_clock(p.out_time)}"), ("Reason", p.reason)]
    return Prepared("create_my_missing_attendance_request", ATTENDANCE_SCREEN, data, "Missing attendance request", rows, warnings,
                    digest_of(user, "create_my_missing_attendance_request", ATTENDANCE_SCREEN, values))


def prepare_absence(db: Session, user: User, p: AbsenceParams) -> Prepared:
    _check_permission(user, "write:request")
    me = _me(db, user)
    if p.day > chat_nlu.today():
        raise ToolRefusal("An absence request is for a day that has already started. For a planned day off, apply for leave instead.")
    values = {"Date": p.day.isoformat(), "FlagType": "Absent", "ExemptionType": "Other", "Reason": p.reason}
    data = _validated(db, user, ABSENCE_SCREEN, _base(me, values))
    warnings = []
    status, _flags, _in, _out = day_status(db, me, p.day)
    if status not in ("Absent", "No Data"):
        warnings.append(f"Your attendance for that day shows \"{status}\", not Absent.")
    rows = [("Date", _show(p.day)), ("Flag type", "Absent"), ("Exemption type", "Other"), ("Reason", p.reason or "--")]
    return Prepared("create_my_absence_request", ABSENCE_SCREEN, data, "Absence (Exemption) request", rows, warnings,
                    digest_of(user, "create_my_absence_request", ABSENCE_SCREEN, values))


# ---------------------------------------------------------------------------------------------------------------- write tools: submit

def find_submitted(db: Session, user: User, screen: str, action_id: str) -> ListRecord | None:
    """The request already filed for this action, if any (a retry after a timeout finds it here instead of filing a second one)."""
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{screen}", ListRecord.created_by == user.full_name).order_by(ListRecord.id.desc()).limit(100)):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if data.get("chatActionId") == action_id and data.get("requesterId") == user.id:
            return row
    return None


def _submitted(row: ListRecord, screen: str, reused: bool) -> Submitted:
    data = row.cells[0]
    title = {LEAVE_SCREEN: "Leave Request", ATTENDANCE_SCREEN: "Attendance Request", ABSENCE_SCREEN: "Exemption Request"}[screen]
    return Submitted(row.id, screen, row.status, f"{title} #{row.id}", _request_route(data), reused)


def submit(db: Session, user: User, prepared: Prepared, action_id: str) -> Submitted:
    """File the prepared request through the same operation as the form, then read the saved row back before reporting it."""
    _check_permission(user, "write:request")
    me = _me(db, user)
    existing = find_submitted(db, user, prepared.screen, action_id)
    if existing is not None:
        return _submitted(existing, prepared.screen, True)
    from app.api.v1.endpoints import requests as endpoint

    data = dict(prepared.data)
    data["employeeId"] = me.id  # again from the login, whatever the draft held
    data["chatActionId"] = action_id
    data["viaAssistant"] = True
    try:
        created = endpoint.create_request(prepared.screen, endpoint.RequestIn(data=data), actor=user, db=db)
    except HTTPException as problem:
        db.rollback()
        detail = problem.detail if isinstance(problem.detail, str) else "The request was not accepted."
        if problem.status_code in (401, 403):
            raise NotAllowed("This needs permissions your account does not have.") from None
        raise ToolRefusal(detail) from None
    row = db.get(ListRecord, created.id)
    stored = row.cells[0] if row and row.cells and isinstance(row.cells[0], dict) else {}
    if row is None or row.screen != f"req:{prepared.screen}" or stored.get("chatActionId") != action_id or str(stored.get("employeeId")) != str(me.id):
        raise RuntimeError("The saved request could not be verified.")  # the caller reports an unknown outcome and checks again
    return _submitted(row, prepared.screen, False)


# ---------------------------------------------------------------------------------------------------------------- the allowlist

@dataclass(frozen=True)
class Tool:
    name: str
    permission: str
    writes: bool
    params: type[_P]
    run: Callable[..., ToolResult] | None = None
    prepare: Callable[..., Prepared] | None = None


TOOLS: dict[str, Tool] = {t.name: t for t in (
    Tool("get_my_attendance", "read:attendance", False, AttendanceQuery, get_my_attendance),
    Tool("get_my_attendance_history", "read:attendance", False, HistoryQuery, get_my_attendance_history),
    Tool("get_my_leave_balance", "read:leave", False, LeaveBalanceQuery, get_my_leave_balance),
    Tool("get_my_leave_requests", "read:request", False, RequestsQuery, get_my_leave_requests),
    Tool("get_my_attendance_requests", "read:request", False, RequestsQuery, get_my_attendance_requests),
    Tool("get_my_absence_requests", "read:request", False, RequestsQuery, get_my_absence_requests),
    Tool("get_my_profile", "read:employee", False, NoParams, get_my_profile),
    Tool("get_my_holidays", "read:leave", False, NoParams, get_my_holidays),
    Tool("navigate_to_employee_page", "", False, NavQuery, navigate_to_employee_page),  # chat_nav decides per page, so no data permission here
    Tool("create_my_leave_request", "write:request", True, LeaveParams, prepare=prepare_leave),
    Tool("create_my_missing_attendance_request", "write:request", True, MissingAttendanceParams, prepare=prepare_missing_attendance),
    Tool("create_my_absence_request", "write:request", True, AbsenceParams, prepare=prepare_absence),
)}


def _tool(name: str, user: User, writes: bool) -> Tool:
    tool = TOOLS.get(name)
    if tool is None or tool.writes != writes:
        raise ToolRefusal("I can't do that.")
    if tool.permission and not access.allows(user, tool.permission):
        raise NotAllowed("This needs permissions your account does not have.")
    return tool


def _params(tool: Tool, raw: dict) -> Any:
    try:
        return tool.params.model_validate(raw)
    except ValidationError as problem:
        first = problem.errors()[0]
        field_name = ".".join(str(part) for part in first.get("loc", ())) or "value"
        raise ToolRefusal(f"I could not use the {field_name.replace('_', ' ')} I was given.") from None


def run_read(name: str, db: Session, user: User, raw: dict) -> ToolResult:
    tool = _tool(name, user, writes=False)
    return tool.run(db, user, _params(tool, raw))  # type: ignore[misc]


def prepare_write(name: str, db: Session, user: User, raw: dict) -> Prepared:
    tool = _tool(name, user, writes=True)
    return tool.prepare(db, user, _params(tool, raw))  # type: ignore[misc]

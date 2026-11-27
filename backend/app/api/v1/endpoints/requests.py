"""Self-service requests (employee transfer, resignation, attendance correction, leave, shift ...).

Every screen stores its rows in `list_records` under `req:<screen>`. A row holds one JSON object in `cells[0]`.

Routing: when the request is created, the approval chain saved for the screen (settings screen ``approval-chains``)
is resolved into ``data["route"]``, a list of levels each naming the approving employee. ``data["level"]`` is the
index of the level that decides next. An "Auto Approved" chain approves the request at once. Without a saved chain
the request has no route and any role holding ``approve:request`` decides it in one step, as before.

The approver of the current level approves or rejects it; the last approval makes it Approved. A role holding
``approve:request`` that is not the current approver may still decide: approving then closes the request as
"Forcefully Approved". Requesters see their own rows, approvers see the rows routed to them, HR sees everything.
"""

import calendar
import json
import re
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import require
from app.db.session import get_db
from app.models import Department, Employee, ListRecord, SettingValue, User
from app.schemas.common import Page
from app.services import access, attendance, audit, employee_change, leave, letters, notifications, payroll, request_payload, separation, separation_policy, scope

router = APIRouter(prefix="/requests", tags=["requests"])

SCREEN = re.compile(r"^[a-z][a-z0-9-]{1,50}$")
MAX_BYTES = 200_000
CHAINS = "approval-chains"
FINAL = {"Approved", "Forcefully Approved", "Rejected", "Cancelled"}
CODE = re.compile(r"\(([^()]+)\)\s*$")


class RequestIn(BaseModel):
    data: dict[str, Any]
    uploaded: bool = False  # a row of an Upload Excel sheet: approved at once when the login may approve requests (nobody has to open every row)


class RequestDecision(BaseModel):
    decision: Literal["Approved", "Rejected", "Cancelled"]
    remark: str = Field(default="", max_length=500)


class RequestFlag(BaseModel):
    flag: bool


class RequestOut(BaseModel):
    id: int
    screen: str
    data: dict[str, Any]
    status: str
    created_by: str
    created_at: datetime
    mine: bool
    # What the caller may do with the row: decide it now, and whether approving closes it.
    can_decide: bool
    final_on_approve: bool
    awaiting_me: bool
    can_delete: bool = False
    can_edit: bool = False
    can_cancel: bool = False
    held_by: str = ""  # "November 2026": the saved payroll that keeps this approved request from being deleted or cancelled (the menu says so)


# Approval only marks the row; payroll/attendance picks the amounts up later — Edit/Delete stay available after Approve.
SOFT_EFFECT = {
    "deduction", "allowance", "bonus", "commission", "reimbursement", "advance-salary", "overtime-request",
    "leave-encashment", "tax-adjustment", "hold-salary", "profit-fund", "loan-request", "loan-adjustment",
    "pf-withdrawal", "gratuity-withdrawal", "suggestions", "additional-info-request",
}


def _key(screen: str) -> str:
    if not SCREEN.match(screen):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown request screen.")
    return f"req:{screen}"


def _stamp() -> str:
    """Local time of the server (the app is used in one time zone); shown as the request's Added On / decision time."""
    return datetime.now().strftime("%d-%b-%Y %I:%M %p")


# Screens that change what people are paid or close an attendance month: filing one takes the matching permission, so an employee cannot raise their own
# salary, bonus or tax relief for a line manager (or a chain set to auto-approve) to wave through. An Employee Exit is approved the moment it is filed and makes the
# employee Inactive, so it is filed by whoever may edit employee records (HR); an employee who wants to leave files a Resignation, which is approved by people.
FILING_PERMISSION = {
    "salary-changes": "write:payroll", "bonus": "write:payroll", "commission": "write:payroll", "tax-adjustment": "write:payroll", "hold-salary": "write:payroll",
    "profit-fund": "write:payroll", "attendance-close": "approve:attendance", "employee-exit": "write:employee",
}
RESERVED = ("route", "level", "approvals", "status", "requesterId", "addedBy", "addedOn", "flag", request_payload.CHECKED)  # written by the server only


# Requests that must not be filed twice while the first one is still waiting: screen -> values that identify the case.
DUPLICATE_KEYS = {"attendance-request": ("AttendanceDate",), "attendance-close": ("PayslipMonth", "Year"), "exemption-request": ("Date", "FlagType")}


def _reject_duplicate(db: Session, screen: str, data: dict[str, Any]) -> None:
    keys = DUPLICATE_KEYS.get(screen)
    if not keys:
        return
    values = data.get("values") or {}
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{screen}", ListRecord.status == "Pending", ListRecord.is_deleted.is_(False))):
        other = _data(row)
        if str(other.get("employeeId")) == str(data.get("employeeId")) and all(str(other.get("values", {}).get(k) or "") == str(values.get(k) or "") for k in keys):
            raise HTTPException(status.HTTP_409_CONFLICT, "A pending request for the same employee and period already exists.")


def _data(row: ListRecord) -> dict[str, Any]:
    return dict(row.cells[0]) if row.cells and isinstance(row.cells[0], dict) else {}


def _current_level(data: dict[str, Any]) -> dict[str, Any] | None:
    route = data.get("route") or []
    level = data.get("level", 0)
    if data.get("status") != "Pending" or not isinstance(route, list) or not isinstance(level, int) or level >= len(route):
        return None
    step = route[level]
    return step if isinstance(step, dict) else None


def _is_level_approver(step: dict[str, Any] | None, actor: User) -> bool:
    return bool(step) and step.get("employeeId") is not None and step.get("employeeId") == actor.employee_id


def _done_levels(data: dict[str, Any]) -> set[Any]:
    return {step.get("level") for step in data.get("approvals", []) if isinstance(step, dict) and step.get("status") == "Approved" and step.get("level") is not None}


def _actor_level(data: dict[str, Any], actor: User) -> dict[str, Any] | None:
    """The route level this actor approves now: the current one, or (parallel routes) any of their levels not yet approved."""
    if data.get("status") != "Pending":
        return None
    if data.get("parallel"):
        done = _done_levels(data)
        for level in data.get("route") or []:
            if isinstance(level, dict) and _is_level_approver(level, actor) and level.get("level") not in done:
                return level
        return None
    current = _current_level(data)
    if _is_level_approver(current, actor):
        return current
    # A level nobody in the company can fill (the "HR" step) belongs to HR, who decide it as an ordinary approval.
    if current and current.get("employeeId") is None and access.allows(actor, "approve:request") and data.get("requesterId") != actor.id:
        return current
    return None


# Payroll lists HR files for other people: the HR login that filed one (a manager included) may also approve it, so it does not wait on a line manager for a figure HR
# entered itself (Approve in the Action menu; what was filed before APPROVED_WHEN_HR_FILES took effect is still waiting). Never a request about the login's own pay.
# Add a screen here to give another list the same rule.
HR_APPROVES_ITS_FILING = {"salary-changes", "allowance", "deduction"}


# Lists HR files itself: a request added there by a login that may approve requests is Approved at once (nothing to approve by hand), unless it is about that login's own pay.
APPROVED_WHEN_HR_FILES = {"salary-changes", "allowance", "deduction"}


def _about_actor(data: dict[str, Any], actor: User) -> bool:
    return actor.employee_id is not None and str(data.get("employeeId")) == str(actor.employee_id)


def _may_decide(data: dict[str, Any], actor: User, screen: str = "") -> tuple[bool, bool]:
    """(may approve or reject now, approving closes the request)."""
    if data.get("status") != "Pending":
        return False, False
    own = data.get("requesterId") == actor.id
    if own and screen in HR_APPROVES_ITS_FILING and access.allows(actor, "approve:request") and not _about_actor(data, actor):
        own = False  # HR filed it for somebody else
    level = _actor_level(data, actor)
    hr = access.allows(actor, "approve:request") and (not own or actor.role == "super_admin")
    if level and not own:
        route = data.get("route") or []
        if data.get("parallel"):
            return True, len(_done_levels(data)) + 1 >= len(route)
        return True, data.get("level", 0) >= len(route) - 1
    if hr:
        # Without a route HR decides in one step; with one, an approval out of turn is forced and final.
        return True, True
    return False, False


def _visible(data: dict[str, Any], actor: User) -> bool:
    if not scope.visible_request(actor, data):
        return False  # a request for somebody outside the login's entities
    if access.allows(actor, "approve:request") or data.get("requesterId") == actor.id:
        return True
    route = data.get("route") or []
    return actor.employee_id is not None and any(isinstance(step, dict) and step.get("employeeId") == actor.employee_id for step in route)


def _screen_of(row: ListRecord) -> str:
    return row.screen.removeprefix("req:")


def _can_delete(row: ListRecord, data: dict[str, Any], actor: User) -> bool:
    """Whoever holds `delete:request` may remove a request that has not taken effect (waiting, rejected or cancelled),
    a soft payroll request that is only consumed on the next run, and an exit whose settlement has not been run.
    Rows the system raised for an exit (requester 0) go with their exit."""
    if not access.allows(actor, "delete:request") or data.get("requesterId") == 0:
        return False
    if row.status in ("Pending", "Rejected", "Cancelled"):
        return True
    if row.status in ("Approved", "Forcefully Approved") and (_screen_of(row) in SOFT_EFFECT or _screen_of(row) == "salary-changes"):
        return True  # a salary change is put back first (payroll.revert_salary_change), and only while no payslip used it
    return row.screen == separation.EXIT and separation.can_delete_exit(data)


APPROVED = ("Approved", "Forcefully Approved")


def _can_cancel(row: ListRecord, data: dict[str, Any], actor: User, db: Session | None = None) -> bool:
    """Cancel (the request stays on the list as Cancelled): the requester while it waits, or HR / the system administrator (`delete:request`) for a payroll list request (deduction,
    allowance, bonus ...): while it waits, or after it was approved as long as the payroll of its month is not saved (an approved payroll request only counts once a payroll is saved)."""
    if data.get("requesterId") == 0:
        return False
    if row.status == "Pending" and data.get("requesterId") == actor.id:
        return True
    screen = _screen_of(row)
    if (screen not in payroll.PAYSLIP_REQUESTS and screen != "salary-changes") or not access.allows(actor, "delete:request"):
        return False
    if db is not None and payroll.closed_request_message(db, screen, data) and not access.allows(actor, "approve:payrollunlock"):
        return False  # a tax adjustment of a closed payroll is for the system administrator (or whoever holds Payroll Unlock)
    if row.status == "Pending":
        return True
    return row.status in APPROVED and db is not None and payroll.saved_payroll_holding(db, screen, data) is None


def _can_edit(row: ListRecord, data: dict[str, Any], actor: User) -> bool:
    """Edit the form values: the requester while Pending, or HR with the filing permission; soft payroll rows stay editable after Approve."""
    if data.get("requesterId") == 0:
        return False
    screen = _screen_of(row)
    needed = FILING_PERMISSION.get(screen, "write:request")
    allowed = access.allows(actor, needed)
    if data.get("requesterId") == actor.id and row.status == "Pending" and access.allows(actor, "write:request"):
        allowed = True
    if not allowed:
        return False
    if row.status in ("Pending", "Rejected"):
        return True
    return row.status in ("Approved", "Forcefully Approved") and screen in SOFT_EFFECT


SNAP_FIELDS = {"country": "country", "province": "province", "city": "city", "area": "area", "vendor": "vendor", "station": "station", "sub": "sub_department",
               "group": "employee_group", "designation": "designation", "division": "division", "grade": "grade", "code": "code"}


def _fill_snap(data: dict[str, Any], employees: dict[int, Employee]) -> dict[str, Any]:
    """The employee details a request list shows (Employee Details column, scope filters): the snapshot taken when the request was filed, and for what it has blank (a request filed
    without one, an upload, an import) the employee's details as they are in the database now."""
    raw = data.get("employeeId")
    employee = employees.get(int(raw)) if str(raw or "").isdigit() else None
    if employee is None:
        return data
    snap = dict(data.get("snap") or {})
    for key, column in SNAP_FIELDS.items():
        if not str(snap.get(key) or "").strip() or snap.get(key) == "--":
            snap[key] = getattr(employee, column) or snap.get(key, "")
    if not str(snap.get("department") or "").strip() or snap.get("department") == "--":
        snap["department"] = employee.department.name if employee.department else snap.get("department", "")
    return {**data, "snap": snap}


def _out(row: ListRecord, actor: User, db: Session | None = None) -> RequestOut:
    screen = _screen_of(row)
    data = request_payload.for_reading(db, screen, _data(row))  # a payload filed before the payload rules is cleaned before any browser gets it
    can, final = _may_decide(data, actor, screen)
    can_delete = _can_delete(row, data, actor)
    can_edit = _can_edit(row, data, actor)
    # Hide Edit, and Delete of an approved request, when the Salary payslip of its month is already saved (filing is blocked the same way). A request that is waiting, rejected or
    # cancelled is in no payslip, so a saved payroll does not hold it.
    held_by = ""
    if db is not None and (can_delete or can_edit):
        saved = payroll.approved_payslip_request_message(db, screen, data)
        if saved:
            can_edit = False
        if can_delete and row.status in APPROVED:
            held = payroll.saved_payroll_holding(db, screen, data) if screen == "salary-changes" else (payroll.request_payslip_month(db, data) if saved else None)
            if held:
                held_by, can_delete = f"{calendar.month_name[held[1]]} {held[0]}", False
    return RequestOut(
        id=row.id, screen=screen, data=data, status=row.status, created_by=row.created_by,
        created_at=row.created_at, mine=data.get("requesterId") == actor.id, can_decide=can, final_on_approve=final,
        awaiting_me=_actor_level(data, actor) is not None, can_delete=can_delete, can_edit=can_edit, can_cancel=_can_cancel(row, data, actor, db), held_by=held_by,
    )


DEFAULT_CHAIN: dict[str, Any] = {"mode": "multi", "levels": [{"type": "other", "role": "Employee Reporting Line Manager"}]}
# Leave goes to the line manager and then to HR (company rule); every other request type stops at the line manager.
DEFAULT_CHAINS: dict[str, dict[str, Any]] = {
    # a letter is reviewed and issued by HR (the Head of HR signs every letter)
    "letter-request": {"mode": "multi", "levels": [{"type": "other", "role": "HR"}]},
    "employee-change": {"mode": "multi", "levels": [{"type": "other", "role": "HR"}]},  # a new CNIC or confirmation date is HR's call
    "leave-request": {"mode": "multi", "levels": [{"type": "other", "role": "Employee Reporting Line Manager"}, {"type": "other", "role": "HR"}]},
}


def _chain(db: Session, screen: str, variant: str) -> dict[str, Any] | None:
    """The saved chain for `screen`, preferring `screen:variant` (for example one per leave type)."""
    fields = [f"{screen}:{variant}", screen] if variant else [screen]
    for field in fields:
        row = db.scalar(select(SettingValue).where(SettingValue.screen == CHAINS, SettingValue.field == field))
        if row and row.value:
            try:
                chain = json.loads(row.value)
            except ValueError:
                continue
            if isinstance(chain, dict) and chain.get("mode") in {"auto", "multi"}:
                return chain
    return None


def _employee_by_label(db: Session, label: str) -> Employee | None:
    """Find "Name (code)" or a bare name."""
    found = CODE.search(label or "")
    if found:
        return db.scalar(select(Employee).where(Employee.code == found.group(1).strip()))
    return db.scalar(select(Employee).where(Employee.name == (label or "").strip())) if label else None


LAYERS = {
    "Employee Reporting Line Manager": 1,
    "Employee Line Manager's Line Manager [Layer 2]": 2,
    "Employee's Line Manager's Chain [Layer 3 ]": 3,
    "Employee's Line Manager's Chain [Layer 4 ]": 4,
}


def _line_manager(db: Session, employee: Employee | None, depth: int) -> Employee | None:
    seen: set[int] = set()
    for _ in range(depth):
        if not employee or not employee.reports_to or employee.id in seen:
            return None
        seen.add(employee.id)
        employee = _employee_by_label(db, employee.reports_to)
    return employee


def _approver(db: Session, level: dict[str, Any], requester: Employee | None) -> tuple[str, Employee | None]:
    """(title, approving employee) for one configured level. Roles this data model cannot resolve return no employee."""
    if level.get("type") == "employee":
        return "Specific Employee", _employee_by_label(db, str(level.get("employee") or ""))
    role = str(level.get("role") or "Employee Reporting Line Manager")
    if level.get("type") == "manager":
        role = "Employee Reporting Line Manager"
    if role in LAYERS:
        return role, _line_manager(db, requester, LAYERS[role])
    if role == "Employee Department Head" and requester and requester.department_id:
        department = db.get(Department, requester.department_id)
        return role, _employee_by_label(db, department.head) if department and department.head else None
    return role, None


def _route(db: Session, chain: dict[str, Any], requester: Employee | None) -> list[dict[str, Any]]:
    route: list[dict[str, Any]] = []
    for index, level in enumerate(chain.get("levels") or [], start=1):
        if not isinstance(level, dict):
            continue
        title, target = _approver(db, level, requester)
        route.append({
            "level": index, "title": title, "employeeId": target.id if target else None,
            "name": target.name if target else ("HR" if title == "HR" else "HR (no approver found)"),
        })
    return route


def _requester_employee(db: Session, data: dict[str, Any], actor: User) -> Employee | None:
    raw = data.get("employeeId")
    try:
        target = int(raw) if raw not in (None, "") else actor.employee_id
    except (TypeError, ValueError):
        target = actor.employee_id
    return db.get(Employee, target) if target else None


def _check_leave(db: Session, data: dict[str, Any]) -> None:
    """Recompute the working days of a leave request and refuse it when the balance cannot cover them."""
    values = dict(data.get("values") or {})
    start, end = leave.parse_day(values.get("FromDate")), leave.parse_day(values.get("ToDate"))
    if not start or not end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "From Date and To Date are required.")
    if end < start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "To Date cannot be before From Date.")
    duration = values.get("Duration") or "Full Day"
    if duration in ("Half Day", "Quarter Day") and end != start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"A {duration.lower()} leave must start and end on the same date.")
    days = leave.working_days(db, start, end, duration)
    if days <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The selected dates have no working day.")
    values["Days"] = str(days)
    data["values"] = values
    data["chainVariant"] = values.get("LeaveType") or ""
    try:
        employee_id = int(data.get("employeeId"))
    except (TypeError, ValueError):
        return
    problem = leave.policy_problem(db, db.get(Employee, employee_id), str(values.get("LeaveType") or ""), days, values)
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    line = next((item for item in leave.summary(db, employee_id, start) if item.leave_type == values.get("LeaveType")), None)
    if line is not None and days > line.available:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Insufficient {line.leave_type} balance: {line.available} day(s) available, {days} requested.")


def _load(db: Session, screen: str, request_id: int, actor: User) -> ListRecord:
    row = db.get(ListRecord, request_id)
    if not row or row.screen != _key(screen) or row.is_deleted or not _visible(_data(row), actor):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found.")
    return row


@router.get("/{screen}", response_model=Page[RequestOut])
def list_requests(
    screen: str,
    page: int = Query(1, ge=1),
    size: int = Query(200, ge=1, le=200),
    state: str = "",
    actor: User = Depends(require("read:request")),
    db: Session = Depends(get_db),
) -> Page[RequestOut]:
    """One page of a request list. The database does the paging wherever it can, so the work of a call does not grow with the size of the table:
    a login that sees every request (it may approve requests and is not limited to some entities) gets its page and the count straight from SQL; anybody else has the rows
    narrowed in SQL to the ones that name them (as requester or as an approver of the route) before the exact visibility rule is applied to that small set."""
    stmt = select(ListRecord).where(ListRecord.screen == _key(screen), ListRecord.is_deleted.is_(False))
    if state:
        stmt = stmt.where(ListRecord.status == state)
    sees_all = access.allows(actor, "approve:request")
    if sees_all and not scope.is_limited(actor):
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        chunk = list(db.scalars(stmt.order_by(ListRecord.id.desc()).offset((page - 1) * size).limit(size)))
    else:
        if not sees_all:
            # The request's JSON as text holds "requesterId": 12 for the requester and "employeeId": 5 for each approver of its route (MySQL and SQLite both write the
            # space; the form without it is matched too). The match is deliberately loose (12 also finds 120): `_visible` below decides, this only keeps the set small.
            marks = [f'"requesterId": {actor.id}', f'"requesterId":{actor.id}']
            if actor.employee_id is not None:
                marks += [f'"employeeId": {actor.employee_id}', f'"employeeId":{actor.employee_id}']
            as_text = cast(ListRecord.cells, String)
            stmt = stmt.where(or_(*[as_text.like(f"%{mark}%") for mark in marks]))
        rows = [row for row in db.scalars(stmt.order_by(ListRecord.id.desc())) if _visible(_data(row), actor)]
        total, chunk = len(rows), rows[(page - 1) * size: page * size]
    ids = {int(d["employeeId"]) for row in chunk if str((d := _data(row)).get("employeeId") or "").isdigit()}
    employees = {e.id: e for e in db.scalars(select(Employee).where(Employee.id.in_(list(ids) or [0])))}
    items = []
    for row in chunk:
        out = _out(row, actor, db)
        out.data = _fill_snap(out.data, employees)
        items.append(out)
    return Page(items=items, total=total, page=page, size=size)


def validate_request(db: Session, actor: User, screen: str, body_data: dict[str, Any]) -> dict[str, Any]:
    """Every check a new request must pass before it is saved; returns the cleaned data (leave days worked out) or raises HTTPException.

    Shared by `create_request` and the HR Assistant (`services/chat_tools.py`), which validates a request before asking the person to confirm it."""
    _key(screen)
    needed = FILING_PERMISSION.get(screen)
    if needed and not access.allows(actor, needed):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission {needed}")
    if len(json.dumps(body_data, default=str)) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The request is too large.")
    data = dict(body_data)
    for reserved in RESERVED:
        data.pop(reserved, None)
    if data.get("employeeId") not in (None, "") and not access.allows(actor, "approve:request"):
        # Employees file requests for themselves only.
        if str(data["employeeId"]) != str(actor.employee_id):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only submit requests for yourself.")
    if screen == "leave-request":
        _check_leave(db, data)
    try:
        request_payload.clean(db, actor, screen, data)  # the hidden payload of a profile / info request: no password, no role, no account fields; dropped on any other screen
        attendance.check_request(screen, data)
        payroll.fill_deduction_from_days(db, screen, data)  # a deduction uploaded as "Count days, Amount 0" gets its Amount from the days
        payroll.check_request(screen, data)
        payroll.check_borrowing(db, screen, data)
        separation_policy.check_request(db, screen, data)
        separation.check_new_exit(db, screen, data)
        employee_change.check_request(db, screen, data)
    except ValueError as problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(problem)) from None
    _reject_duplicate(db, screen, data)
    _guard_closed(db, actor, screen, data)
    return data


def _guard_closed(db: Session, actor: User, screen: str, data: dict[str, Any], saved: bool = True) -> None:
    """Block Tax Adjustment / Deduction / similar when that month's payslip is already Approved; Tax Adjustments also follow the payroll lock day.
    `saved=False` leaves the saved-payslip check out (deleting a request that is waiting, rejected or cancelled: it is in no payslip) but keeps the lock day."""
    approved = payroll.approved_payslip_request_message(db, screen, data) if saved else None
    if approved:
        raise HTTPException(status.HTTP_409_CONFLICT, approved)
    message = payroll.closed_request_message(db, screen, data)
    if message and not access.allows(actor, "approve:payrollunlock"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, message)


@router.post("/{screen}", response_model=RequestOut, status_code=status.HTTP_201_CREATED)
def create_request(screen: str, body: RequestIn, actor: User = Depends(require("write:request")), db: Session = Depends(get_db)) -> RequestOut:
    key = _key(screen)
    data = validate_request(db, actor, screen, body.data)
    attendance.remember_previous(db, screen, data)  # the day as it is now, for "Attendance Request Comparison"
    data.update(requesterId=actor.id, addedBy=actor.full_name, addedOn=_stamp(), status="Pending", approvals=[], level=0, route=[])
    chain = None if screen in separation.AUTO_SCREENS else _chain(db, screen, str(data.get("chainVariant") or ""))  # an Employee Exit is always approved on the spot, whatever chain was saved
    by_default = False
    if chain is None:
        # Nothing saved for this request yet: separations approve themselves, everything else goes to the reporting line manager (HR can still decide out of turn).
        chain = {"mode": "auto", "levels": []} if screen in separation.AUTO_SCREENS else DEFAULT_CHAINS.get(screen, DEFAULT_CHAIN)
        by_default = screen not in separation.AUTO_SCREENS
    if chain and chain["mode"] == "auto":
        data["status"] = "Approved"
        data["approvals"] = [{"by": "Auto Approved", "status": "Approved", "at": data["addedOn"], "remark": ""}]
    elif chain:
        data["route"] = _route(db, chain, _requester_employee(db, data, actor))
        if by_default and not any(step.get("employeeId") for step in data["route"]):
            data["route"] = []  # the default chain found no manager: HR decides in one step, as when nothing is configured
    if (body.uploaded or screen in APPROVED_WHEN_HR_FILES) and data["status"] == "Pending" and access.allows(actor, "approve:request") and (actor.role == "super_admin" or not _about_actor(data, actor)):
        # An Upload Excel row, or a request on a list HR files itself (Salary Changes), added by somebody who may approve requests: the filing is the approval, so it is Approved at once
        # and nothing waits for a manual approval. A request about the login's own pay still goes the long way (only the super administrator may approve their own).
        data["status"], data["route"] = "Approved", []
        data["approvals"] = [{"by": actor.full_name, "status": "Approved", "at": data["addedOn"], "remark": "Uploaded from Excel" if body.uploaded else "Filed by HR"}]
    if screen == "employee-exit":
        separation_policy.apply(db, data)  # the reason decides the rehire answer, the cooling-off period and the notice deduction
    if data["status"] == "Approved":
        attendance.apply_approved(db, screen, data, actor.full_name)
        payroll.apply_approved(db, screen, data)
        employee_change.apply_approved(db, screen, data, actor.full_name)
    row = ListRecord(screen=key, cells=[data], status=data["status"], created_by=actor.full_name)
    db.add(row)
    db.flush()
    if data["status"] == "Approved":
        letters.on_request_approved(db, screen, data, actor.full_name, row.id)
    if screen == "employee-exit":
        separation.on_exit_created(db, row, _route)
        diff = separation.inactivate_for_exit(db, row)  # Employee Separation makes the employee Inactive straight away
        if diff:
            audit.record(db, actor, "deactivate", "employee", data.get("employeeId"), {"changes": diff, "exit": row.id})
    notifications.request_created(db, screen, row.id, data, actor)
    audit.record(db, actor, "create", "request", f"{screen}:{row.id}"[:60])
    db.commit()
    return _out(row, actor, db)


@router.patch("/{screen}/{request_id}/decision", response_model=RequestOut)
def decide_request(screen: str, request_id: int, body: RequestDecision, actor: User = Depends(require("read:request")), db: Session = Depends(get_db)) -> RequestOut:
    row = _load(db, screen, request_id, actor)
    data = _data(row)
    if row.status != "Pending" and not (body.decision == "Cancelled" and row.status in APPROVED):  # HR may still cancel an approved payroll request (below)
        raise HTTPException(status.HTTP_409_CONFLICT, f"Request is already {row.status}.")
    if body.decision == "Rejected" and not body.remark.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give a reason for rejecting this request.")
    if body.decision == "Approved":
        _guard_closed(db, actor, screen, data)
    step = {"by": actor.full_name, "status": body.decision, "at": _stamp(), "remark": body.remark.strip()}
    if body.decision == "Cancelled":
        if not _can_cancel(row, data, actor, db):
            closed = payroll.closed_request_message(db, screen, data) if access.allows(actor, "delete:request") else None
            if closed and not access.allows(actor, "approve:payrollunlock"):
                raise HTTPException(status.HTTP_403_FORBIDDEN, closed)
            held = payroll.saved_payroll_holding(db, screen, data) if row.status in APPROVED and access.allows(actor, "delete:request") else None
            if held:
                raise HTTPException(status.HTTP_409_CONFLICT, payroll.held_message(*held, screen))  # the payroll that pays it is saved: Unsave it first
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the requester, HR or the system administrator can cancel a request.")
        if row.status in APPROVED and screen == "salary-changes" and payroll.revert_salary_change(db, data):
            step["remark"] = (step["remark"] + " " if step["remark"] else "") + f"Salary put back to {data['reverted']['to']}."
        outcome = "Cancelled"
    else:
        can, final = _may_decide(data, actor, screen)
        if not can:
            if data.get("requesterId") == actor.id:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot decide your own request.")
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This request is waiting for another approver.")
        level = _actor_level(data, actor)
        if body.decision == "Rejected":
            outcome = "Rejected"
        elif level is not None:
            if not data.get("parallel"):
                data["level"] = data.get("level", 0) + 1
            outcome = "Approved" if final else "Pending"
        else:
            outcome = "Forcefully Approved" if data.get("route") else "Approved"
        if level:
            step["level"] = level.get("level")
            step["employeeId"] = level.get("employeeId")
        if outcome == "Forcefully Approved":
            step["status"] = "Forcefully Approved"
    data["status"] = outcome
    data["approvals"] = [*data.get("approvals", []), step]
    if outcome in ("Approved", "Forcefully Approved"):
        attendance.apply_approved(db, screen, data, actor.full_name)
        payroll.apply_approved(db, screen, data)
        employee_change.apply_approved(db, screen, data, actor.full_name)
        letters.on_request_approved(db, screen, data, actor.full_name, row.id)
    if outcome != "Pending":
        separation.on_decision(db, screen, data, outcome)
    row.cells = [data]
    row.status = outcome
    row.modified_by = actor.full_name
    notifications.request_decided(db, screen, row.id, data, actor, outcome, body.remark)
    audit.record(db, actor, body.decision.lower(), "request", f"{screen}:{row.id}"[:60])
    db.commit()
    return _out(row, actor, db)


@router.put("/{screen}/{request_id}", response_model=RequestOut)
def update_request(screen: str, request_id: int, body: RequestIn, actor: User = Depends(require("write:request")), db: Session = Depends(get_db)) -> RequestOut:
    """Change the form values of a request that may still be edited (Pending / Rejected, or a soft payroll row after Approve). Status and the approval route stay as they are."""
    row = _load(db, screen, request_id, actor)
    data = _data(row)
    if not _can_edit(row, data, actor) or screen in request_payload.SCREENS:  # a profile / info request is the employee form: its summary is written by the server from the payload
        raise HTTPException(status.HTTP_409_CONFLICT, "This request cannot be edited.")
    _guard_closed(db, actor, screen, data)
    incoming = dict(body.data)
    for reserved in RESERVED:
        incoming.pop(reserved, None)
    needed = FILING_PERMISSION.get(screen)
    if needed and not access.allows(actor, needed):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission {needed}")
    if len(json.dumps(incoming, default=str)) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The request is too large.")
    values = incoming.get("values")
    if not isinstance(values, dict):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The form values are required.")
    probe = {**data, "values": values}
    if screen == "leave-request":
        _check_leave(db, probe)
    try:
        attendance.check_request(screen, probe)
        payroll.fill_deduction_from_days(db, screen, probe)  # an Edit that empties the Amount and gives a Count of days works the amount out again
        payroll.check_request(screen, probe)
        payroll.check_borrowing(db, screen, probe)
        separation_policy.check_request(db, screen, probe)
        employee_change.check_request(db, screen, probe)
    except ValueError as problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(problem)) from None
    data["values"] = probe.get("values") or values
    attendance.remember_previous(db, screen, data)  # an edited request may be about another day; the day still holds what it had (nothing is applied before approval)
    row.cells = [data]
    row.modified_by = actor.full_name
    audit.record(db, actor, "update", "request", f"{screen}:{row.id}"[:60], {"employee": data.get("employee"), "code": data.get("code"), "status": row.status})
    db.commit()
    return _out(row, actor, db)


@router.delete("/{screen}/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_request(screen: str, request_id: int, actor: User = Depends(require("delete:request")), db: Session = Depends(get_db)) -> None:
    """Take a request back (it stays in the audit trail). Waiting / rejected / cancelled, soft payroll after Approve, or an exit before its settlement is run."""
    row = _load(db, screen, request_id, actor)
    data = _data(row)
    if data.get("requesterId") == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "This request was raised by the system for an exit; delete the exit instead.")
    _guard_closed(db, actor, screen, data, saved=row.status in APPROVED)  # a waiting, rejected or cancelled request is in no payslip, so a saved payroll does not hold it (the lock day still does)
    if row.status in APPROVED:
        held = payroll.saved_payroll_holding(db, screen, data) if screen == "salary-changes" else None
        if held:
            raise HTTPException(status.HTTP_409_CONFLICT, payroll.held_message(*held, screen))
    if not _can_delete(row, data, actor):
        raise HTTPException(status.HTTP_409_CONFLICT, "This request has already taken effect, so it cannot be deleted." if row.screen != separation.EXIT else "The final settlement of this exit has already been run, so it cannot be deleted.")
    if row.screen == separation.EXIT:
        for linked in separation.linked_rows(db, row.id):
            linked.is_deleted = True
            linked.modified_by = actor.full_name
    row.is_deleted = True
    if row.status in APPROVED and screen == "salary-changes" and payroll.revert_salary_change(db, data):
        row.cells = [data]  # the salary is back to what it was before this change
    if row.screen == separation.EXIT:
        diff = separation.reactivate_for_deleted_exit(db, row)
        if diff:
            audit.record(db, actor, "update", "employee", data.get("employeeId"), {"changes": diff, "exit": row.id})
    row.modified_by = actor.full_name
    audit.record(db, actor, "delete", "request", f"{screen}:{row.id}"[:60], {"employee": data.get("employee"), "code": data.get("code"), "status": row.status})
    db.commit()


@router.patch("/{screen}/{request_id}/flag", response_model=RequestOut)
def flag_request(screen: str, request_id: int, body: RequestFlag, actor: User = Depends(require("read:request")), db: Session = Depends(get_db)) -> RequestOut:
    """Mark/UnMark (the bookmark on each row). Anyone who can see the request may toggle it."""
    row = _load(db, screen, request_id, actor)
    data = _data(row)
    data["flag"] = "Mark" if body.flag else "UnMark"
    row.cells = [data]
    db.commit()
    return _out(row, actor, db)

"""System logs: who signed in or out and what each person did, for Organization > System Logs (Data Logs and User Last Login).

Three things write a line:
  * the sign-in endpoints (`record`): Login, Login Failed (the e-mail that was tried is kept, never the password) and Logout;
  * `after_request`, called by the middleware in main.py after every API answer: a successful change (Create / Update / Delete / Approve) is a line, and so is opening a
    single record, a report or a dashboard (View). Plain list loads and background polling are not logged, and the same view repeated within a minute is one line;
  * nothing else; the line is written after the answer has gone out and a failure to write it never breaks the request (the screen then just has no new line).

Reading is `data_rows` (one line per event) and `last_logins` (each login's latest Login line). The employee details next to a line come from the person's record
when the screen is opened. Who may read: `read:datalog` (Data Logs), `read:lastlogin` (User Last Login).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date, datetime, timedelta

import jwt
from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.session import open_session
from app.core.permissions import SYSTEM_DEVELOPER
from app.models import Department, Employee, SystemLog, User

log = logging.getLogger("inoviohcm.system_log")

MAX_ROWS = 5000  # a screen shows the newest this many lines of the search; the answer says how many matched
VIEW_REPEAT_SECONDS = 60  # the same person opening the same thing again within this time is not a new line
API = "/api/v1"
NO_LINE = {"/auth/login", "/auth/logout", "/auth/token", "/auth/refresh", "/auth/setup-password", "/auth/2fa/verify", "/auth/2fa/setup", "/auth/2fa/enable"}  # unsigned calls, or written by their own endpoint
NO_LINE_PREFIX = ("/notifications", "/chat", "/health", "/system-logs", "/audit-logs")

# First part of the address -> the module as the System Logs screen names it.
MODULES = {
    "employees": "Employee", "attendance": "Attendance", "attendance-requests": "Attendance", "schedules": "Attendance", "work-schedules": "Attendance",
    "leave": "Leave", "leave-requests": "Leave", "leave-balances": "Leave", "leave-quotas": "Leave", "payroll": "Payroll", "reports": "Reports", "dashboard": "Dashboard",
    "separation": "Employee Separation", "helpdesk": "Help Desk", "letters": "Letters", "auth": "Login Account", "users": "Login Account",
}
# Screens of the request and list endpoints (`/requests/leave-request`, `/records/payroll-bank`) are told apart by a word in their name.
SCREEN_WORDS = (("leave", "Leave"), ("attendance", "Attendance"), ("exemption", "Attendance"), ("overtime", "Attendance"), ("shift", "Attendance"), ("payroll", "Payroll"),
                ("loan", "Payroll"), ("salary", "Payroll"), ("payslip", "Payroll"), ("separation", "Employee Separation"), ("resign", "Employee Separation"), ("letter", "Letters"),
                ("ticket", "Help Desk"), ("employee", "Employee"))
APPROVAL_WORDS = {"approve", "approval", "decision", "reject"}

_recent: dict[tuple, float] = {}
_guard = threading.Lock()
_warned = False


def client_ip(request: Request) -> str:
    """Where the call came from. Behind a reverse proxy (TRUST_FORWARDED_FOR=true) the first X-Forwarded-For address is the visitor's own."""
    if get_settings().trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded[:64]
    return (request.client.host if request.client else "")[:64]


def screen_size(request: Request) -> str:
    """The browser's screen size ("1920x1080") from the X-Screen-Resolution header the web app sends; anything else is dropped."""
    value = request.headers.get("x-screen-resolution", "").strip().lower()
    return value if re.fullmatch(r"\d{3,5}x\d{3,5}", value) else ""


def record(db: Session, request: Request, user: User | None, action: str, log_type: str, module: str, detail: str = "", name: str = "") -> None:
    """Add one line (the caller commits). `name` is for a person who is not a login, such as the e-mail of a failed sign-in."""
    db.add(SystemLog(
        user_id=user.id if user else None, user_name=(user.full_name if user else name)[:190], action=action, log_type=log_type, module=module,
        detail=detail[:255], ip_address=client_ip(request), screen_resolution=screen_size(request),
    ))


def try_record(db: Session, request: Request, user: User | None, action: str, log_type: str, module: str, detail: str = "", name: str = "") -> None:
    """`record` for the sign-in endpoints: a log line that cannot be written (the system_logs migration is not applied yet) must never stop someone signing in."""
    global _warned
    try:
        with db.begin_nested():
            record(db, request, user, action, log_type, module, detail, name)
    except SQLAlchemyError:
        if not _warned:
            _warned = True
            log.warning("system log line not written (is the system_logs migration applied?)", exc_info=True)


def _module_of(parts: list[str]) -> str:
    first = parts[0] if parts else ""
    if first in ("records", "requests", "uploads") and len(parts) > 1:
        screen = parts[1].lower()
        return next((module for word, module in SCREEN_WORDS if word in screen), "Organization")
    return MODULES.get(first, "Organization")


def classify(method: str, path: str, status: int) -> tuple[str, str, str, str] | None:
    """(action, log type, module, detail) for a call that deserves a line, else None. `path` is the address after /api/v1."""
    if path == "/dashboard/system":
        return None  # the System page refreshes every few seconds; a line each minute would fill System Logs
    if status >= 400 or path in NO_LINE or path.startswith(NO_LINE_PREFIX):
        return None
    parts = [part for part in path.split("/") if part]
    module = _module_of(parts)
    detail = f"{method} {path}"
    if module == "Reports":
        return ("View", "ReportView", module, detail) if method in ("GET", "POST") else None
    if module == "Dashboard" and method == "GET":
        return "View", "DashboardView", module, "GET /dashboard"
    if method == "GET":
        return ("View", "View", module, detail) if parts and parts[-1].isdigit() else None  # one record opened, not a list loading
    if method == "DELETE":
        return "Delete", "Delete", module, detail
    action = "Approve" if APPROVAL_WORDS & set(parts) else ("Update" if method in ("PUT", "PATCH") else "Create")
    return action, ("Insert" if action == "Create" else "Update"), module, detail


def _repeated(user_id: int, entry: tuple[str, str, str, str]) -> bool:
    """True when this person already got this View line a moment ago (the dashboard asks the server for several parts at once)."""
    action, log_type, module, detail = entry
    if action != "View":
        return False
    key = (user_id, log_type, module, "" if log_type == "DashboardView" else detail)
    now = time.monotonic()
    with _guard:
        for old in [old for old, stamp in _recent.items() if now - stamp > VIEW_REPEAT_SECONDS]:
            del _recent[old]
        if key in _recent:
            return True
        _recent[key] = now
    return False


def _sign_in_token(request: Request) -> str:
    """The sign-in token of a call: the Authorization header (API clients) or the browser's session cookie (the web app), by the same rule as `api/deps.py`."""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:]
    from app.api.deps import cookie_token  # imported late: the dependencies module imports services

    return cookie_token(request) or ""


def wants_line(request: Request, status: int) -> bool:
    """Whether this answered call gets a System Logs line. Decided without touching the database, so the event loop can ask before it spends a worker thread (a busy server
    must not make every answer, a 503 included, wait for a free thread just to find out there is nothing to write)."""
    if not request.url.path.startswith(API) or not _sign_in_token(request):
        return False
    return classify(request.method, request.url.path[len(API):], status) is not None


def after_request(request: Request, status: int) -> None:
    """Write the line for an API call that has been answered. Never raises."""
    global _warned
    if not request.url.path.startswith(API):
        return
    entry = classify(request.method, request.url.path[len(API):], status)
    token = _sign_in_token(request)
    if not entry or not token:
        return
    try:
        payload = decode_access_token(token)
        if payload.get("purpose"):
            return
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return
    if _repeated(user_id, entry):
        return
    try:
        with open_session() as db:
            user = db.get(User, user_id)
            if user and user.is_active:
                record(db, request, user, *entry)
                db.commit()
    except Exception:  # noqa: BLE001 - a log line must never break the request (also when the system_logs migration is not applied yet)
        if not _warned:
            _warned = True
            log.warning("system log line not written (is the system_logs migration applied?)", exc_info=True)


# ---- reading --------------------------------------------------------------------------------------------------------

# Filter name on the screen -> where it is kept (the employee's record; the department is a table of its own).
ORG_COLUMNS = {
    "countryName": Employee.country, "provinceName": Employee.province, "cityName": Employee.city, "areaName": Employee.area, "vendorName": Employee.vendor,
    "stationName": Employee.station, "departmentName": Department.name, "employeeGroup": Employee.employee_group,
}
TEXT_FILTERS = {"iPAddress": SystemLog.ip_address, "screenResolution": SystemLog.screen_resolution, "code": Employee.code, "employeeName": SystemLog.user_name}
MULTI_FILTERS = (*ORG_COLUMNS, "subDeptName", "userName")


def _joined(*columns):
    return (
        select(*columns).select_from(SystemLog)
        .outerjoin(User, User.id == SystemLog.user_id).outerjoin(Employee, Employee.id == User.employee_id).outerjoin(Department, Department.id == Employee.department_id)
    )


def _narrow(stmt, filters: dict, limited: bool = False, hide_developers: bool = False):
    if hide_developers:  # the developer login does not appear to anybody else
        stmt = stmt.where(User.id.is_(None) | (User.role != SYSTEM_DEVELOPER))
    if limited:  # a login limited to some entities sees only the lines of the people in them (the employee is joined through the session's own limit)
        stmt = stmt.where(Employee.id.is_not(None))
    for key, column in ORG_COLUMNS.items():
        if filters.get(key):
            stmt = stmt.where(column.in_(filters[key]))
    if filters.get("subDeptName"):  # the screen shows "Department -> Sub department"; the record keeps the last part
        stmt = stmt.where(Employee.sub_department.in_([value.split(" -> ")[-1] for value in filters["subDeptName"]]))
    if filters.get("userName"):
        stmt = stmt.where(SystemLog.user_name.in_(filters["userName"]))
    for key, column in TEXT_FILTERS.items():
        if filters.get(key):
            stmt = stmt.where(func.lower(column).contains(filters[key][0].lower(), autoescape=True))
    for key, column in (("module", SystemLog.module), ("logType", SystemLog.log_type)):
        if filters.get(key):
            stmt = stmt.where(column == filters[key][0])
    if filters.get("from"):
        stmt = stmt.where(SystemLog.created_at >= datetime.combine(date.fromisoformat(filters["from"][0]), datetime.min.time()))
    if filters.get("to"):
        stmt = stmt.where(SystemLog.created_at < datetime.combine(date.fromisoformat(filters["to"][0]) + timedelta(days=1), datetime.min.time()))
    return stmt


def _person(user: User | None, employee: Employee | None, department: Department | None) -> dict[str, str]:
    sub = (employee.sub_department if employee else "") or ""
    dept = (department.name if department else "") or ""
    return {
        "code": (employee.code if employee else "") or "",
        "countryName": (employee.country if employee else "") or "", "provinceName": (employee.province if employee else "") or "",
        "cityName": (employee.city if employee else "") or "", "areaName": (employee.area if employee else "") or "",
        "vendorName": (employee.vendor if employee else "") or "", "stationName": (employee.station if employee else "") or "", "departmentName": dept,
        "subDeptName": sub if "->" in sub or not sub else f"{dept} -> {sub}" if dept else sub,
        "employeeGroup": (employee.employee_group if employee else "") or "",
    }


def data_rows(db: Session, filters: dict, limited: bool = False, hide_developers: bool = False) -> dict:
    """The Data Logs lines that match, newest first (at most MAX_ROWS of them), with how many matched."""
    total = db.scalar(_narrow(_joined(func.count(SystemLog.id)), filters, limited, hide_developers)) or 0
    found = db.execute(_narrow(_joined(SystemLog, User, Employee, Department), filters, limited, hide_developers).order_by(SystemLog.id.desc()).limit(MAX_ROWS)).all()
    rows = [{
        "id": f"data-{line.id}", "timeStamp": line.created_at.strftime("%d-%b-%Y %I:%M %p"), "userName": line.user_name, "action": line.action, "logType": line.log_type,
        "module": line.module, "screenResolution": line.screen_resolution, "iPAddress": line.ip_address, "description": line.detail, **_person(user, employee, department),
    } for line, user, employee, department in found]
    return {"rows": rows, "total": total}


def last_logins(db: Session, filters: dict, limited: bool = False, hide_developers: bool = False) -> dict:
    """Each login's most recent successful sign-in, newest first."""
    latest = select(SystemLog.user_id.label("user_id"), func.max(SystemLog.id).label("line")).where(SystemLog.action == "Login", SystemLog.user_id.is_not(None)).group_by(SystemLog.user_id).subquery()
    found = db.execute(
        _narrow(_joined(SystemLog, User, Employee, Department).join(latest, latest.c.line == SystemLog.id), filters, limited, hide_developers).order_by(SystemLog.created_at.desc(), SystemLog.id.desc())
    ).all()
    rows = [{
        "id": f"login-{line.id}", "userName": line.user_name, "lastLoginDate": line.created_at.strftime("%d-%b-%Y"), "lastLoginTime": line.created_at.strftime("%I:%M %p"),
        "iPAddress": line.ip_address, **_person(user, employee, department),
    } for line, user, employee, department in found]
    return {"rows": rows, "total": len(rows)}


def options(db: Session, limited: bool = False, hide_developers: bool = False) -> dict:
    """What the filters offer: every login (name, code and where they work) and the values the organisation columns hold."""
    people = []
    stmt = select(User, Employee, Department).outerjoin(Employee, Employee.id == User.employee_id).outerjoin(Department, Department.id == Employee.department_id).order_by(User.full_name)
    if limited:
        stmt = stmt.where(Employee.id.is_not(None))
    if hide_developers:
        stmt = stmt.where(User.role != SYSTEM_DEVELOPER)
    for user, employee, department in db.execute(stmt):
        people.append({"name": user.full_name, "designation": (employee.designation if employee else "") or "", **_person(user, employee, department)})
    lookups = {key: sorted({person[key] for person in people if person[key] and person[key] != "--"}) for key in (*ORG_COLUMNS, "subDeptName")}
    return {"people": people, "lookups": lookups}

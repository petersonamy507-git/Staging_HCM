"""Entity rights: a login can be limited to one or more entities (employee groups, such as JD Tech or Ink Blaze), or have all of them.

The list is kept per employee (`employee_permissions.entities`, set on Employee > Employee Role) and applies to that employee's login. An empty list means All
Entities, which is what everybody had before this existed. A limited login sees, and can change, only the employees whose Employee Group is in its list (and
itself), with everything that belongs to them: attendance, leave, payroll, requests, letters, tickets, reports and dashboards.

How it is enforced: `install` runs once per request (from `current_user`) and puts the limit on the database session. From then on, every ORM query of
the session is narrowed to the employees in scope and to the rows that belong to them (`_limit`, one `with_loader_criteria` per table), so a screen or a
report that forgets the rule still cannot read another entity. The pieces a query cannot cover (request rows and payroll lists, which keep the employee inside
JSON; creating or moving an employee) are checked with `covers`, `covers_group`, `visible_request` and `visible_record`.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import event, or_, select
from sqlalchemy.orm import Session, with_loader_criteria

from app.models import (
    AttendanceDay, AttendanceRequest, DevicePunch, Employee, EmployeePermission, EmployeeSalary, LeaveBalance, LeaveQuota, LeaveRequest, Letter, Payslip,
    ShiftOverride, Ticket, User, WorkSchedule,
)

KEY = "entity_scope"
# Tables that belong to one employee through `employee_id`; a row without an employee (a deleted one) is hidden from a limited login.
OWNED = (AttendanceDay, ShiftOverride, EmployeeSalary, Payslip, AttendanceRequest, LeaveRequest, Letter, LeaveBalance, LeaveQuota, WorkSchedule)
# Rows whose employee is optional (a punch of an unknown code, a ticket about nobody in particular).
OPTIONAL = (DevicePunch, Ticket)


def entities_of(db: Session, employee_id: int | None) -> list[str] | None:
    """The entities set for an employee, or None for All Entities."""
    if not employee_id:
        return None
    value = db.scalar(select(EmployeePermission.entities).where(EmployeePermission.employee_id == employee_id))
    groups = [str(item) for item in (value or []) if str(item).strip()]
    return groups or None


def install(db: Session, user: User) -> None:
    """Limit this request's session to the login's entities (nothing happens for a login with All Entities)."""
    user.entities = None
    user.entity_ids = None
    db.info.pop(KEY, None)
    groups = entities_of(db, user.employee_id)
    if groups is None:
        return
    table = Employee.__table__.c
    ids = {row[0] for row in db.execute(select(table.id).where(table.employee_group.in_(groups)))}  # a Core select: not narrowed itself
    ids.add(user.employee_id)
    user.entities, user.entity_ids = groups, ids
    db.info[KEY] = {"groups": groups, "own": user.employee_id}


@event.listens_for(Session, "do_orm_execute")
def _limit(state) -> None:
    scope = state.session.info.get(KEY)
    if scope is None or not state.is_select:
        return
    groups, own = scope["groups"], scope["own"]
    table = Employee.__table__.c
    inside = select(table.id).where(table.employee_group.in_(groups))
    options = [with_loader_criteria(Employee, or_(Employee.employee_group.in_(groups), Employee.id == own))]
    options += [with_loader_criteria(model, or_(model.employee_id.in_(inside), model.employee_id == own)) for model in OWNED]
    options += [with_loader_criteria(model, or_(model.employee_id.is_(None), model.employee_id.in_(inside), model.employee_id == own)) for model in OPTIONAL]
    state.statement = state.statement.options(*options)


def is_limited(user: User) -> bool:
    return getattr(user, "entities", None) is not None


def covers(user: User, employee_id: Any) -> bool:
    """Whether the login may work with this employee."""
    ids = getattr(user, "entity_ids", None)
    if ids is None:
        return True
    try:
        return int(employee_id) in ids
    except (TypeError, ValueError):
        return False


def covers_group(user: User, group: str) -> bool:
    groups = getattr(user, "entities", None)
    return groups is None or group in groups


def require_group(user: User, group: str) -> None:
    """Stops a limited login from adding an employee to, or moving one into, an entity it does not have."""
    if not covers_group(user, group):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only work with employees of your own entities.")


def visible_request(user: User, data: dict[str, Any]) -> bool:
    """A request row (the employee is inside its data) is hidden from a limited login when it is for somebody outside its entities."""
    if not is_limited(user) or data.get("requesterId") == user.id:
        return True
    return data.get("employeeId") in (None, "") or covers(user, data.get("employeeId"))


def hidden_codes(db: Session, user: User) -> set[str]:
    """The codes of the employees a limited login may not see."""
    if not is_limited(user):
        return set()
    table = Employee.__table__.c
    return {row[0] for row in db.execute(select(table.code).where(table.employee_group.not_in(user.entities), table.id != user.employee_id))}


def visible_record(cells: list, hidden: set[str]) -> bool:
    """A per-employee list row (payroll lists keep the employee as a code or as "Name (code)" in one of the first cells)."""
    for cell in cells[:4]:
        text = str(cell).strip()
        if text in hidden:
            return False
        if text.endswith(")") and "(" in text and text[text.rfind("(") + 1:-1].strip() in hidden:
            return False
    return True

"""Deleting an employee (Employee List > Action > Delete) hides the person; it does not erase them.

Who may: a login that holds `delete:employee` and has All Entities (`may_delete`). The system administrator has both; an HR login has them unless its entities
were limited on Employee > Employee Role. Nobody deletes their own record.

What it does (`remove`): the row gets `is_deleted`, its employee code is freed for a new employee (the old one is kept under `profile._deleted`), and the
person's logins are switched off and their email freed the same way. Nothing that belongs to the employee is removed: attendance, leave, salary, payslips,
letters and requests stay in the database, so a developer can bring the employee back (`restore`).

How it is hidden: `_hide` narrows every ORM query of every session, as the entity rights do (services/scope.py): the employee is left out, and so are the
rows that belong to them, so a list, a report, a payroll run or an import that knows nothing of this rule still never meets a deleted employee. Core selects
(`Employee.__table__`) are not narrowed. A query that must see deleted employees asks for it: `.execution_options(include_deleted=True)`.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import event, or_, select
from sqlalchemy.orm import Session, with_loader_criteria

from app.models import Employee, PayslipDisbursement, User
from app.services import access, scope

INCLUDE = "include_deleted"
CODE_LENGTH = Employee.__table__.c.code.type.length
EMAIL_LENGTH = User.__table__.c.email.type.length


def _criteria() -> list:
    table = Employee.__table__.c
    gone = select(table.id).where(table.is_deleted.is_(True))
    options = [with_loader_criteria(Employee, Employee.is_deleted.is_(False), include_aliases=True)]
    options += [with_loader_criteria(model, model.employee_id.not_in(gone)) for model in (*scope.OWNED, PayslipDisbursement)]
    options += [with_loader_criteria(model, or_(model.employee_id.is_(None), model.employee_id.not_in(gone))) for model in scope.OPTIONAL]
    return options


_OPTIONS = _criteria()  # the same for every query: built once


@event.listens_for(Session, "do_orm_execute")
def _hide(state) -> None:
    # A column load refreshes an object the code already holds (the employee being deleted, for one), so it is not narrowed.
    if not state.is_select or state.is_column_load or state.execution_options.get(INCLUDE):
        return
    state.statement = state.statement.options(*_OPTIONS)


def may_delete(user: User) -> bool:
    """Delete is for a login with `delete:employee` and All Entities."""
    return access.allows(user, "delete:employee") and not scope.is_limited(user)


def logins_of(db: Session, employee: Employee) -> list[User]:
    return list(db.scalars(select(User).where(User.employee_id == employee.id)))


def remove(db: Session, employee: Employee, by: str) -> dict:
    """Hide the employee and switch their logins off; returns what was kept for a restore."""
    kept = {"code": employee.code, "by": by, "at": datetime.now().isoformat(timespec="seconds"), "logins": []}
    for user in logins_of(db, employee):
        kept["logins"].append({"id": user.id, "email": user.email, "active": user.is_active})
        user.email = f"deleted-{user.id}-{user.email}"[:EMAIL_LENGTH]  # the address is free for a new login
        user.is_active = False  # and the open sessions of this one end
    suffix = f"~{employee.id}"
    employee.code = f"{employee.code[:CODE_LENGTH - len(suffix)]}{suffix}"  # the code is unique in the table: free it for a new employee
    employee.profile = {**(employee.profile or {}), "_deleted": kept}
    employee.is_deleted = True
    employee.modified_by = by
    return kept


def restore(db: Session, employee_id: int) -> Employee | None:
    """Bring a deleted employee back (no screen does this: a developer runs it). The code and the login emails return when nobody took them meanwhile;
    the logins stay switched off until somebody activates them."""
    employee = db.scalar(select(Employee).where(Employee.id == employee_id).execution_options(**{INCLUDE: True}))
    if employee is None or not employee.is_deleted:
        return None
    profile = dict(employee.profile or {})
    kept = profile.pop("_deleted", None) or {}
    table = Employee.__table__.c
    code = str(kept.get("code") or "")
    if code and db.scalar(select(table.id).where(table.code == code)) is None:
        employee.code = code
    for login in kept.get("logins") or []:
        user = db.get(User, login.get("id"))
        email = str(login.get("email") or "")
        if user is not None and email and db.scalar(select(User.id).where(User.email == email)) is None:
            user.email = email
    employee.profile = profile
    employee.is_deleted = False
    return employee

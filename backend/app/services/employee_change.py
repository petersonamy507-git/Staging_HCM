"""Employee detail change requests: a new CNIC or a new confirmation date, applied once HR approves.

Both are details the rest of the system relies on (identity checks, the confirmation letter, probation reminders), so they are
changed by an approved request rather than by anyone editing the record; the change appears in the Employee History report.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import Employee
from app.services import audit, data_quality
from app.services import leave as leave_service

SCREEN = "employee-change"
TYPES = ("CNIC", "Confirmation Date")


def _employee(db: Session, data: dict[str, Any]) -> Employee | None:
    try:
        return db.get(Employee, int(data.get("employeeId")))
    except (TypeError, ValueError):
        return None


def check_request(db: Session, screen: str, data: dict[str, Any]) -> None:
    if screen != SCREEN:
        return
    values = data.get("values") or {}
    kind, new = str(values.get("ChangeType") or ""), str(values.get("NewValue") or "").strip()
    employee = _employee(db, data)
    if employee is None:
        raise ValueError("Select the employee.")
    if kind not in TYPES:
        raise ValueError("Choose what to change: CNIC or Confirmation Date.")
    if kind == "CNIC":
        if not new:
            raise ValueError("Enter the new CNIC.")
        if data_quality.digits(new) == data_quality.digits(employee.cnic):
            raise ValueError("That is already the employee's CNIC.")
        problem = data_quality.identity_problem(db, employee, new)
        if problem:
            raise ValueError(problem)
    elif leave_service.parse_day(new) is None:
        raise ValueError("Enter the new confirmation date.")


def apply_approved(db: Session, screen: str, data: dict[str, Any], by: str) -> None:
    if screen != SCREEN:
        return
    employee = _employee(db, data)
    values = data.get("values") or {}
    if employee is None:
        return
    new = str(values.get("NewValue") or "").strip()
    before = audit.employee_snapshot(employee)
    if values.get("ChangeType") == "CNIC":
        employee.cnic = new
    elif values.get("ChangeType") == "Confirmation Date":
        day = leave_service.parse_day(new)
        if day is None:
            return
        employee.profile = {**(employee.profile or {}), "ConfirmationDate": day.isoformat()}
    db.flush()
    diff = audit.employee_changes(before, audit.employee_snapshot(employee))
    if diff:
        audit.record(db, None, "update", "employee", employee.id, {"changes": diff, "by": by, "request": SCREEN})

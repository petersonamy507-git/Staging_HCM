"""Leave quota of a newly confirmed employee.

Company rule: on probation only sick leave can be taken, and the other leave entitlements are allotted when the employee is
confirmed, pro-rated for the part of the year that is left (the month of confirmation counts as a full month).
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, LeaveQuota, ListRecord
from app.services import leave as leave_service

SOURCE = "confirmation"


def confirmed(changes: list[dict[str, Any]]) -> bool:
    """Whether an employee edit moved the status from probation to a confirmed one."""
    return any(item.get("type") == "Change in Employee Status" and str(item.get("from") or "").lower() in ("probation", "probationary")
               and str(item.get("to") or "").lower() not in ("probation", "probationary", "notice period", "") for item in changes)


def prorated(entitled: Decimal, month: int) -> Decimal:
    """The share of a yearly entitlement for the months from `month` to December, to the nearest half day."""
    months = Decimal(13 - month)
    return ((entitled * months / 12) * 2).quantize(Decimal(1), rounding=ROUND_HALF_UP) / 2


def assign_on_confirmation(db: Session, employee: Employee, today: date | None = None) -> list[str]:
    """Creates the pro-rated quota rows of this year; returns the leave types that got one. Never touches a quota that exists."""
    today = today or date.today()
    confirmed_on = leave_service.parse_day(str((employee.profile or {}).get("ConfirmationDate") or ""))
    month = confirmed_on.month if confirmed_on and confirmed_on.year == today.year else (1 if confirmed_on and confirmed_on.year < today.year else today.month)
    start, end = date(today.year, 1, 1), date(today.year, 12, 31)
    have = {q.leave_type.lower() for q in db.scalars(select(LeaveQuota).where(LeaveQuota.employee_id == employee.id, LeaveQuota.quota_start <= end, LeaveQuota.quota_end >= start))}
    gender = str((employee.profile or {}).get("Gender") or "").strip()
    given = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == leave_service.LEAVE_TYPE_SCREEN, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        cells = row.cells if isinstance(row.cells, list) else []
        if not cells or row.status == "Inactive":
            continue
        name = str(cells[0]).strip()
        if name.lower() in have:
            continue  # a quota that exists (imported or given before) is never doubled
        allowed_for = leave_service._at(cells, 5, "--ALL--")
        if allowed_for in ("Male", "Female") and gender and gender != allowed_for:
            continue
        try:
            entitled = Decimal(leave_service._at(cells, 1, "0") or "0")
        except ArithmeticError:
            continue
        share = prorated(entitled, month)
        if share <= 0:
            continue
        db.add(LeaveQuota(
            employee_code=employee.code, employee_id=employee.id, employee_name=employee.name, station=employee.station, department=employee.department.name if employee.department else "",
            employee_group=employee.employee_group, designation=employee.designation, source=f"{SOURCE}:{today.year}", leave_type=name, quota_start=start, quota_end=end,
            allowed=share, remaining=share,
        ))
        given.append(name)
    db.flush()
    return given


def after_employee_change(db: Session, employee: Employee, changes: list[dict[str, Any]]) -> None:
    if confirmed(changes):
        assign_on_confirmation(db, employee)

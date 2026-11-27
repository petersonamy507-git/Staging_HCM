from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import require
from app.db.session import get_db
from app.models import Employee, User
from app.services import access, leave

router = APIRouter(prefix="/leave", tags=["leave"])


class LeaveDays(BaseModel):
    days: Decimal


class SummaryLine(BaseModel):
    leave_type: str
    entitled: Decimal
    taken: Decimal
    pending: Decimal
    club_sandwich: Decimal
    carried_over: Decimal
    compensatory: Decimal
    balance: Decimal
    available: Decimal
    quota_start: date | None
    quota_end: date | None


def _day(value: str, label: str) -> date:
    parsed = leave.parse_day(value)
    if not parsed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{label} is not a valid date.")
    return parsed


@router.get("/days", response_model=LeaveDays)
def leave_days(
    from_date: str, to_date: str, duration: str = "Full Day",
    _: User = Depends(require("read:leave")), db: Session = Depends(get_db),
) -> LeaveDays:
    return LeaveDays(days=leave.working_days(db, _day(from_date, "From Date"), _day(to_date, "To Date"), duration))


@router.get("/summary", response_model=list[SummaryLine])
def leave_summary(
    employee_id: int, on: str = Query(""),
    actor: User = Depends(require("read:leave")), db: Session = Depends(get_db),
) -> list[SummaryLine]:
    if actor.employee_id != employee_id and not (access.allows(actor, "approve:leave") or access.allows(actor, "approve:request")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only see your own leave summary.")
    if not db.get(Employee, employee_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    day = leave.parse_day(on) or date.today()
    return [
        SummaryLine(
            leave_type=line.leave_type, entitled=line.entitled, taken=line.taken, pending=line.pending, club_sandwich=line.club_sandwich,
            carried_over=line.carried_over, compensatory=line.compensatory, balance=line.balance, available=line.available,
            quota_start=line.period[0], quota_end=line.period[1],
        )
        for line in leave.summary(db, employee_id, day)
    ]

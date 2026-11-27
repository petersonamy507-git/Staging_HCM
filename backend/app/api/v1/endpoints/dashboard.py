"""Dashboard data. Attendance, payroll and matrix are HR views; the organogram is readable by everyone who can read employees."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import current_user, require
from app.db.session import get_db
from app.models import User
from app.services import access, attendance as att
from app.services import dashboard as service
from app.services import host_metrics
from app.services import leave as leave_service
from app.services import reports as report_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])
HR = "approve:attendance"


def _scope(request: Request, db: Session):
    return service.scope(db, dict(request.query_params))


def _guard(call):
    try:
        return call()
    except report_service.ReportError as problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(problem)) from None


@router.get("/options")
def filter_options(_: User = Depends(require("read:employee")), db: Session = Depends(get_db)) -> dict[str, list[str]]:
    return service.options(db)


@router.get("/system")
def system_performance(actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Live CPU, memory, disks, database and website speed. Full access and the developer only; everyone else gets 404."""
    if not host_metrics.may_see(actor):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return host_metrics.snapshot(db)


@router.get("/attendance")
def attendance(
    request: Request, day: str = "Today", quick_day: str = "", activity_day: str = "", summary_day: str = "", quick: str = "Late", group_by: str = "Department Wise", summary_status: str = "Present",
    _: User = Depends(require(HR)), db: Session = Depends(get_db),
) -> dict[str, Any]:
    today, loaded = att.effective_day(db, date.today())
    on = today - timedelta(days=1) if day == "Yesterday" else today
    def other(name: str) -> date | None:
        return (today - timedelta(days=1) if name == "Yesterday" else today) if name else None

    quick_on, activity_on, summary_on = other(quick_day), other(activity_day), other(summary_day)
    employees = _scope(request, db)
    if len(employees) > service.MAX_CELLS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Too many employees. Narrow the filters.")
    note = f"Attendance has been loaded up to {loaded.strftime('%d-%b-%Y')}, so the figures are for that day." if loaded else ""
    return {"day": str(on), "note": note, **service.attendance_overview(db, employees, on, quick, group_by, summary_status, quick_on, activity_on, summary_on), "devices": []}


@router.get("/attendance/entries")
def attendance_entries(
    request: Request, from_date: str, to_date: str, kind: str = Query("missing", pattern="^(missing|absent)$"),
    _: User = Depends(require(HR)), db: Session = Depends(get_db),
) -> dict[str, Any]:
    start, end = leave_service.parse_day(from_date), leave_service.parse_day(to_date)
    if not start or not end or end < start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a valid From and To date.")
    return {"rows": _guard(lambda: service.attendance_entries(db, _scope(request, db), start, end, kind))}


@router.get("/payroll/{card}")
def payroll_card(
    card: str, request: Request, year: int | None = None, month: int | None = Query(None, ge=1, le=12),
    actor: User = Depends(require("read:payroll")), db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _guard(lambda: service.payroll_card(db, _scope(request, db), card, year, month))


@router.get("/matrix")
def matrix(request: Request, _: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    return service.matrix(db, _scope(request, db))


@router.get("/organogram")
def organogram(request: Request, parent: int | None = None, _: User = Depends(require("read:employee")), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return service.organogram(db, _scope(request, db), parent)


@router.get("/ess")
def ess(month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), employee_id: int | None = None, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _guard(lambda: service.ess_overview(db, actor, month, employee_id))


class PhotoIn(BaseModel):
    image: str = Field(default="", max_length=service.MAX_PHOTO_CHARS + 100)


@router.put("/ess/photo")
def ess_photo(body: PhotoIn, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, str]:
    """Change or clear (empty image) the signed-in employee's own profile picture."""
    _guard(lambda: service.set_photo(db, actor, body.image))
    db.commit()
    return {"status": "saved"}


@router.post("/ess/mark")
def ess_mark(actor: User = Depends(require("write:attendance")), db: Session = Depends(get_db)) -> dict[str, str]:
    result = _guard(lambda: service.mark_attendance(db, actor))
    db.commit()
    return result

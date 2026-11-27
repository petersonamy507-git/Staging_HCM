"""Company-wide leave quota, leave balance and work schedule reports (HR only)."""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import require
from app.db.session import get_db
from app.models import LeaveBalance, LeaveQuota, User, WorkSchedule
from app.schemas.common import ORMModel, Page

router = APIRouter(tags=["staffing"])


class _Snapshot(ORMModel):
    id: int
    employee_code: str
    employee_id: int | None = None
    employee_name: str
    station: str
    department: str
    employee_group: str
    designation: str
    source: str


class LeaveQuotaOut(_Snapshot):
    leave_type: str
    quota_start: date | None = None
    quota_end: date | None = None
    compensatory: Decimal
    allowed: Decimal
    carried_over: Decimal
    taken: Decimal
    club_sandwich: Decimal
    penalty: Decimal
    pending: Decimal
    remaining: Decimal


class LeaveBalanceOut(_Snapshot):
    grade: str
    period_year: int
    period_month: int
    figures: dict[str, float]


class WorkScheduleOut(_Snapshot):
    schedule_name: str
    month: int
    year: int


class BalancePage(Page[LeaveBalanceOut]):
    columns: list[str]


class Options(BaseModel):
    departments: list[str]
    stations: list[str]
    values: list[str]  # leave types / schedule names
    periods: list[str]  # leave-quota years, or "YYYY-MM" for the monthly reports


def _filter(stmt, model, q: str, department: str, station: str):
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(model.employee_name.ilike(like), model.employee_code.ilike(like)))
    if department:
        stmt = stmt.where(model.department == department)
    if station:
        stmt = stmt.where(model.station == station)
    return stmt


def _page(db: Session, stmt, model, page: int, size: int):
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(model.employee_name, model.id).offset((page - 1) * size).limit(size)).all()
    return rows, total


def _distinct(db: Session, column, *where) -> list[str]:
    stmt = select(column).distinct().where(column != "", *where).order_by(column)
    return [str(v) for v in db.scalars(stmt)]


@router.get("/leave-quotas", response_model=Page[LeaveQuotaOut])
def list_leave_quotas(
    q: str = "", department: str = "", station: str = "", leave_type: str = "", year: str = "",
    page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=200),
    _: User = Depends(require("read:staffing")), db: Session = Depends(get_db),
) -> Page[LeaveQuotaOut]:
    stmt = _filter(select(LeaveQuota), LeaveQuota, q, department, station)
    if leave_type:
        stmt = stmt.where(LeaveQuota.leave_type == leave_type)
    if year:
        stmt = stmt.where(LeaveQuota.source == f"leave-quota:{year}")
    rows, total = _page(db, stmt, LeaveQuota, page, size)
    return Page(items=[LeaveQuotaOut.model_validate(r) for r in rows], total=total, page=page, size=size)


@router.get("/leave-quotas/options", response_model=Options)
def leave_quota_options(_: User = Depends(require("read:staffing")), db: Session = Depends(get_db)) -> Options:
    periods = [s.split(":", 1)[1] for s in _distinct(db, LeaveQuota.source)]
    return Options(departments=_distinct(db, LeaveQuota.department), stations=_distinct(db, LeaveQuota.station),
                   values=_distinct(db, LeaveQuota.leave_type), periods=periods)


@router.get("/leave-balances", response_model=BalancePage)
def list_leave_balances(
    q: str = "", department: str = "", station: str = "", period: str = "",
    page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=200),
    _: User = Depends(require("read:staffing")), db: Session = Depends(get_db),
) -> BalancePage:
    stmt = _filter(select(LeaveBalance), LeaveBalance, q, department, station)
    if period:
        stmt = stmt.where(LeaveBalance.source == f"leave-balance:{period}")
    rows, total = _page(db, stmt, LeaveBalance, page, size)
    columns: list[str] = []
    for row in rows:
        columns.extend(key for key in row.figures if key not in columns)
    return BalancePage(items=[LeaveBalanceOut.model_validate(r) for r in rows], total=total, page=page, size=size, columns=columns)


@router.get("/leave-balances/options", response_model=Options)
def leave_balance_options(_: User = Depends(require("read:staffing")), db: Session = Depends(get_db)) -> Options:
    periods = [s.split(":", 1)[1] for s in _distinct(db, LeaveBalance.source)]
    return Options(departments=_distinct(db, LeaveBalance.department), stations=_distinct(db, LeaveBalance.station), values=[], periods=periods)


@router.get("/work-schedules", response_model=Page[WorkScheduleOut])
def list_work_schedules(
    q: str = "", department: str = "", station: str = "", schedule_name: str = "", period: str = "",
    page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=200),
    _: User = Depends(require("read:staffing")), db: Session = Depends(get_db),
) -> Page[WorkScheduleOut]:
    stmt = _filter(select(WorkSchedule), WorkSchedule, q, department, station)
    if schedule_name:
        stmt = stmt.where(WorkSchedule.schedule_name == schedule_name)
    if period:
        stmt = stmt.where(WorkSchedule.source == f"work-schedule:{period}")
    rows, total = _page(db, stmt, WorkSchedule, page, size)
    return Page(items=[WorkScheduleOut.model_validate(r) for r in rows], total=total, page=page, size=size)


@router.get("/work-schedules/options", response_model=Options)
def work_schedule_options(_: User = Depends(require("read:staffing")), db: Session = Depends(get_db)) -> Options:
    periods = [s.split(":", 1)[1] for s in _distinct(db, WorkSchedule.source)]
    return Options(departments=_distinct(db, WorkSchedule.department), stations=_distinct(db, WorkSchedule.station),
                   values=_distinct(db, WorkSchedule.schedule_name), periods=periods)

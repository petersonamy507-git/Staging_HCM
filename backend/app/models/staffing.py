"""Per-employee leave and schedule data (imported from the FlowHCM report exports).

Rows keep a snapshot of the employee's name and org placement because the source files are point-in-time
reports. ``source`` names the import batch (for example ``leave-quota:2026``); re-importing a batch replaces only
the rows carrying that source, never rows entered any other way.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import JSON, Date, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class _EmployeeSnapshot:
    employee_code: Mapped[str] = mapped_column(String(30), index=True, nullable=False)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    employee_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    station: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    department: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    employee_group: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    designation: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    source: Mapped[str] = mapped_column(String(60), index=True, default="", nullable=False)


class LeaveQuota(Base, TimestampMixin, _EmployeeSnapshot):
    __tablename__ = "leave_quotas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    leave_type: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    quota_start: Mapped[date | None] = mapped_column(Date)
    quota_end: Mapped[date | None] = mapped_column(Date)
    compensatory: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, nullable=False)
    allowed: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, nullable=False)
    carried_over: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, nullable=False)
    taken: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, nullable=False)
    club_sandwich: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, nullable=False)
    penalty: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, nullable=False)
    pending: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, nullable=False)
    remaining: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, nullable=False)


class LeaveBalance(Base, TimestampMixin, _EmployeeSnapshot):
    """One employee's monthly Leave Balance Report line. ``figures`` is keyed by the report's column titles."""

    __tablename__ = "leave_balances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    grade: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    period_year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    period_month: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    figures: Mapped[dict] = mapped_column(JSON, nullable=False)


class WorkSchedule(Base, TimestampMixin, _EmployeeSnapshot):
    __tablename__ = "work_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    schedule_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    month: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)

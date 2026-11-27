"""Day-level attendance: punches, per-day shift changes, monthly schedule templates and repost history.

A schedule template names a shift (or "OFF") for each day of one month. Employees are put on a template through
``work_schedules`` rows (the same table the imported Work Schedule report fills), so imported and app schedules
behave alike. ``shift_overrides`` replace the scheduled shift for single days (Amend Employee Shift, approved shift
requests). ``attendance_days`` hold the actual in/out times; days without a row have no punches. ``device_punches`` keep every raw punch a biometric
device reported (with the device's name), for the Machine Logs and Location reports.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class ScheduleTemplate(Base, TimestampMixin):
    __tablename__ = "schedule_templates"
    __table_args__ = (UniqueConstraint("name", "year", "month", name="uq_schedule_template_month"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    month: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    # {"1": "0900 AM 0600 PM", "2": "OFF", ...}; a missing day has no shift.
    days: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)


class ShiftOverride(Base, TimestampMixin):
    __tablename__ = "shift_overrides"
    __table_args__ = (UniqueConstraint("employee_id", "day", name="uq_shift_override_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    shift: Mapped[str] = mapped_column(String(120), nullable=False)
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)


class AttendanceDay(Base, TimestampMixin):
    __tablename__ = "attendance_days"
    __table_args__ = (UniqueConstraint("employee_id", "day", name="uq_attendance_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True, nullable=False)
    day: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    date_in: Mapped[date | None] = mapped_column(Date)
    time_in: Mapped[str] = mapped_column(String(5), default="", nullable=False)
    date_out: Mapped[date | None] = mapped_column(Date)
    time_out: Mapped[str] = mapped_column(String(5), default="", nullable=False)
    # Last computed status and flags (refreshed by saves and by Attendance Repost).
    status: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    flags: Mapped[list | None] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)


class AttendanceRepost(Base, TimestampMixin):
    __tablename__ = "attendance_reposts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    from_day: Mapped[date] = mapped_column(Date, nullable=False)
    to_day: Mapped[date] = mapped_column(Date, nullable=False)
    employees: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reposted_by: Mapped[str] = mapped_column(String(190), default="", nullable=False)


class DevicePunch(Base, TimestampMixin):
    """One raw punch as a device reported it. The employee link is empty when the punch code belongs to nobody (yet)."""

    __tablename__ = "device_punches"
    __table_args__ = (UniqueConstraint("punch_code", "punched_at", "device", name="uq_device_punch"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    punch_code: Mapped[str] = mapped_column(String(40), nullable=False)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    punched_at: Mapped[datetime] = mapped_column(DateTime, index=True, nullable=False)
    device: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    # What the device recorded the punch as: "in" (Check-In), "out" (Check-Out), "break", or empty when it did not say (a text log, an older read).
    state: Mapped[str] = mapped_column(String(8), default="", nullable=False)

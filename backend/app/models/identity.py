from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class Department(Base, TimestampMixin):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    code: Mapped[str] = mapped_column(String(30), default="", nullable=False)
    station: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    head: Mapped[str] = mapped_column(String(160), default="", nullable=False, server_default="")
    description: Mapped[str] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(160), default="", nullable=False, server_default="")
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False, server_default="")

    employees: Mapped[list["Employee"]] = relationship(back_populates="department")


class Employee(Base, TimestampMixin):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    punch: Mapped[str] = mapped_column(String(30), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(160), index=True, nullable=False)
    cnic: Mapped[str] = mapped_column(String(30), default="", nullable=False)
    emirates_id: Mapped[str] = mapped_column(String(30), default="", nullable=False)
    username: Mapped[str] = mapped_column(String(190), default="", nullable=False)
    account_status: Mapped[str] = mapped_column(String(20), default="Active", index=True, nullable=False)
    # Employee List > Delete: the row stays but every query leaves it out (services/employee_delete.py).
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True, nullable=False)
    employment_status: Mapped[str] = mapped_column(String(30), default="Permanent", nullable=False)
    country: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    province: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    city: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    area: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    station: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id", ondelete="SET NULL"), index=True)
    sub_department: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    employee_group: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    designation: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    division: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    grade: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    joining_date: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    vendor: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    role_name: Mapped[str] = mapped_column(String(60), default="Employee", nullable=False)
    manual_attendance: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    web_attendance: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reports_to: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    birthday: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    anniversary: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    created_by: Mapped[str] = mapped_column(String(160), default="", nullable=False, server_default="")  # who made the record (the Employee List shows it under Added On)
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False, server_default="")
    # Personal, banking and document details from the employee template (mobile, father name, bank account,
    # passport, ...). Only returned by the single-employee endpoint, and only to HR roles.
    profile: Mapped[dict | None] = mapped_column(JSON)

    department: Mapped[Department | None] = relationship(back_populates="employees")


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(190), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), default="employee", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"))
    # Two-factor sign-in (services/two_factor.py): the secret is encrypted, the recovery codes are hashes, `totp_step` is the last code time step accepted.
    totp_secret: Mapped[str | None] = mapped_column(String(255))
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    totp_step: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    totp_recovery: Mapped[list | None] = mapped_column(JSON)
    # Carried by every sign-in token (`tv`); Sign Out, a deactivation or a change of role adds one, which ends every session opened before it (api/deps.py).
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    employee: Mapped[Employee | None] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    resource: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    resource_id: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

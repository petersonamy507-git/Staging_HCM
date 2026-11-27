"""Employee salaries and generated payslips.

The payroll setup (company) policies live in settings screens ``payroll-setup:<name>``; per-employee payroll lists
(recurring allowances and deductions, opening PF, fund management, salary distribution, CPR) are ``list_records``
under ``payroll-*`` screens. Requests (advance salary, bonus, loans, ...) are ``req:*`` rows like every other request.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class EmployeeSalary(Base, TimestampMixin):
    __tablename__ = "employee_salaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), unique=True, index=True, nullable=False)
    payroll_setup: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    salary_type: Mapped[str] = mapped_column(String(30), default="Monthly Salary", nullable=False)
    monthly_gross: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    # Overtime rates, payment method and bank, fixed deduction type, hourly/daily rates (Salary Setup form).
    details: Mapped[dict | None] = mapped_column(JSON)
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)


class Payslip(Base, TimestampMixin):
    __tablename__ = "payslips"
    __table_args__ = (UniqueConstraint("employee_id", "year", "month", "payslip_type", name="uq_payslip_month"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True, nullable=False)
    year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    month: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    payroll_setup: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    payslip_period: Mapped[str] = mapped_column(String(30), default="Monthly Payslip", nullable=False)
    payslip_type: Mapped[str] = mapped_column(String(30), default="Salary", nullable=False)
    gross: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    additions: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    deductions: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    tax: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    net: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    # {"earnings": [[label, amount]], "deductions": [[label, amount]], "attendance": {...}, "employer": [[label, amount]]}
    lines: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="Pending", index=True, nullable=False)
    held: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    disbursed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    approvals: Mapped[list | None] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)


class PayslipDisbursement(Base, TimestampMixin):
    """The disbursement ledger: one row each time a payslip is disbursed or its disbursement is reversed, so the history outlives the payslip's current `disbursed` flag.
    `payslip_id` is a plain number (no foreign key) so a reversed payslip that is unsaved afterwards keeps its history; year, month and type say which payslip it was."""

    __tablename__ = "payslip_disbursements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payslip_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True, nullable=False)
    year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    month: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    payslip_type: Mapped[str] = mapped_column(String(30), default="Salary", nullable=False)
    action: Mapped[str] = mapped_column(String(20), index=True, nullable=False)  # Disbursed | Reversed
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0, nullable=False)  # the payslip's net at that moment
    by_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    remark: Mapped[str] = mapped_column(String(500), default="", nullable=False)

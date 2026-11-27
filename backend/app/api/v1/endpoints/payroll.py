"""Salary Setup, Process Payroll, Payslip Approvals, balances and Process Salary Distribution.

HR routes need the payroll permission. `/payroll/my-payslips` lets any signed-in user read their own approved payslips.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from io import BytesIO

import openpyxl
import threading
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, require
from app.api.v1.endpoints.attendance import OrgFilter, _details
from app.core.security import create_payslip_token, payslip_token_matches, verify_password
from app.db.session import get_db
from app.models import Employee, EmployeeSalary, Payslip, PayslipDisbursement, SettingValue, User
from app.schemas.common import Page
from app.services import access, audit, bank_advice, notifications, payslip_sheet, reports_payroll, separation, xlsx_import
from app.services import attendance as att
from app.services import payroll as engine
from app.services import leave as leave_service

router = APIRouter(prefix="/payroll", tags=["payroll"])
READ, WRITE, APPROVE = "read:payroll", "write:payroll", "approve:payroll"
UNLOCK = "approve:payrollunlock"  # changing a payroll after its lock day: the system administrator, or somebody the administrator gave it


# ---- Upload Payroll -----------------------------------------------------------------------------------------------

UPLOAD_KINDS = {"payroll-summary": "Payroll Summary", "payroll-disbursement": "Payroll Summary (final disbursement)", "salary-sheet": "Salary Sheet", "salary-change": "Salary Change", "employer-banks": "Employer Bank Details", "employee-bank-details": "Employee Bank Details (Employees and Employer)", "bank-codes": "IBFT Bank Codes"}
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
TEMPLATE_COLUMNS = ["S#", "Salary Period", "EmployeeCode", "EmployeeName", "TotalAllowances", "Bonus", "Commisions", "Overtime Amount", "Adjustments", "IncomeTax", "EOBI", "AbsentDeduction",
                    "LWPDeduction", "PreJoiningDeduction", "AdvanceSalary", "Loans", "Deductions", "Total"]


@router.get("/upload/template")
def upload_template(_: User = Depends(require(WRITE))) -> Response:
    """A sample workbook in the Payroll Summary layout: one row per employee and salary month."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Payroll Summary"
    sheet.append([None, None, "Payroll Summary"])
    sheet.append([None, None, "One row per employee and salary month. Keep the header row; leave out columns you do not need."])
    sheet.append([])
    sheet.append(TEMPLATE_COLUMNS)
    sheet.append([1, "September 2026", "E-1001", "Sample Employee", 100000, 0, 0, 0, 0, 5000, 0, 0, 0, 0, 0, 0, 0, 95000])
    out = BytesIO()
    book.save(out)
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": 'attachment; filename="PayrollUploadTemplate.xlsx"'})


@router.post("/upload")
async def upload_payroll(file: UploadFile, pending: bool = False, actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Load payslips from a workbook: a Payroll Summary (one payslip per employee and month), a Salary Sheet (salaries, bank details,
    attendance days) or a Salary Change report. With ``pending`` the payslips wait for payslip approval instead of loading as paid history."""
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The file is larger than 8 MB.")
    try:
        rows = xlsx_import.read_rows(BytesIO(content))
        kind = xlsx_import.kind_of(rows)
    except Exception:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That file is not a payroll workbook (.xlsx titled Payroll Summary, Salary Sheet Report or Salary Change Report).") from None
    if kind not in UPLOAD_KINDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Upload a Payroll Summary, Final Disbursement, Salary Sheet, Salary Change or Employer Bank Details workbook.")
    try:
        from app.services import report_import

        summary = report_import.import_payroll_summary(db, rows, pending=pending) if kind == "payroll-summary" else xlsx_import.HANDLERS[kind](db, rows)
    except KeyError as missing:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"The workbook has no {missing} column.") from None
    except ValueError as problem:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(problem)) from None
    audit.record(db, actor, "import", "payroll", kind, {k: v for k, v in summary.items() if isinstance(v, (int, str))})
    db.commit()
    return {"kind": UPLOAD_KINDS[kind], "summary": summary}


# ---- Salary Setup -------------------------------------------------------------------------------------------------


class SalaryIn(BaseModel):
    payroll_setup: str = Field(min_length=1, max_length=120)
    salary_type: Literal["Monthly Salary", "Hourly Salary", "Daily Salary"] = "Monthly Salary"
    monthly_gross: Decimal = Field(ge=0, le=Decimal("999999999"))
    details: dict[str, Any] = Field(default_factory=dict)


class SalaryOut(SalaryIn):
    employee_id: int
    modified_by: str
    updated_at: datetime | None


@router.get("/salaries/{employee_id}", response_model=SalaryOut | None)
def get_salary(employee_id: int, _: User = Depends(require(READ)), db: Session = Depends(get_db)) -> SalaryOut | None:
    row = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee_id))
    if not row:
        return None
    return SalaryOut(employee_id=employee_id, payroll_setup=row.payroll_setup, salary_type=row.salary_type, monthly_gross=row.monthly_gross,
                     details=row.details or {}, modified_by=row.modified_by, updated_at=row.updated_at)


@router.put("/salaries/{employee_id}", response_model=SalaryOut)
def save_salary(employee_id: int, body: SalaryIn, actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> SalaryOut:
    if not db.get(Employee, employee_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    row = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee_id))
    if row is None:
        row = EmployeeSalary(employee_id=employee_id)
        db.add(row)
    old_gross = row.monthly_gross
    row.payroll_setup, row.salary_type, row.monthly_gross, row.details, row.modified_by = body.payroll_setup, body.salary_type, body.monthly_gross, body.details, actor.full_name
    db.flush()
    audit.record(db, actor, "update", "salary", employee_id)
    if old_gross is not None and old_gross != row.monthly_gross:
        audit.record(db, actor, "update", "employee", employee_id, {"changes": [{"type": "Change in Salary", "from": f"{old_gross:,.2f}", "to": f"{row.monthly_gross:,.2f}"}]})
    db.commit()
    return get_salary(employee_id, actor, db)  # type: ignore[return-value]


# ---- Process Payroll / Payslip Approvals --------------------------------------------------------------------------


class RunIn(BaseModel):
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    payroll_setup: str = ""


@router.post("/run")
def run_payroll(body: RunIn, org: OrgFilter = Depends(), actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> dict[str, Any]:
    employees = org.employees(db)
    setup = body.payroll_setup.strip() if body.payroll_setup not in ("--ALL--",) else ""
    _guard_open(db, actor, _setups_of(db, employees, setup), body.year, body.month)
    made, skipped = engine.run(db, employees, body.year, body.month, setup, actor.full_name)
    db.flush()
    audit.record(db, actor, "run", "payroll", f"{body.year}-{body.month:02d}", {"payslips": len(made)})
    db.commit()
    return {"payslips": len(made), "skipped": skipped[:50], "skipped_total": len(skipped)}


def _setups_of(db: Session, employees: list[Employee], wanted: str = "") -> set[str]:
    """The payroll setups these employees are paid under (only `wanted` when one is named)."""
    ids = [e.id for e in employees]
    found = {s.payroll_setup for s in db.scalars(select(EmployeeSalary).where(EmployeeSalary.employee_id.in_(ids or [0])))}
    return {wanted} if wanted and wanted in found else found


def _guard_open(db: Session, actor: User, setups: set[str], year: int, month: int) -> None:
    """A payroll is closed from the day after its lock day: unsave, delete and run again then need `approve:payrollunlock`."""
    closed = engine.closed_setups(db, setups, year, month)
    if closed and not access.allows(actor, UNLOCK):
        raise HTTPException(status.HTTP_403_FORBIDDEN, engine.closed_message(closed, year, month))


class PreviewIn(RunIn):
    employee_ids: list[int] = Field(default_factory=list, max_length=5000)  # recalculate only these (the row's refresh button)
    only_remaining: bool = False  # Only Remaining Employees: leave out people who already have a payslip for the month
    move_to_fnf: str = ""  # Yes = open exits only; No or blank = everybody else (people in Employee Separation are not in the monthly run)


def _run_list(body: PreviewIn, org: OrgFilter, db: Session) -> list[Employee]:
    """The people a Preview (and its sheet) covers: the filters, the chosen ids, Move To FnF and Only Remaining Employees."""
    org.exits = body.move_to_fnf == "Yes"
    employees = [e for e in org.employees(db) if not body.employee_ids or e.id in body.employee_ids]
    if body.move_to_fnf == "Yes":  # people in Employee Separation are otherwise left out by OrgFilter
        exiting = separation.open_exit_ids(db)
        employees = [e for e in employees if e.id in exiting]
    elif org.inactive:  # inactive people asked for: OrgFilter then lists the open exits too, and they are never in the monthly run
        exiting = separation.open_exit_ids(db)
        employees = [e for e in employees if e.id not in exiting]
    if body.only_remaining:
        have = {slip.employee_id for slip in db.scalars(select(Payslip).where(Payslip.year == body.year, Payslip.month == body.month, Payslip.payslip_type == "Salary", Payslip.employee_id.in_([e.id for e in employees] or [0])))}
        employees = [e for e in employees if e.id not in have]
    return employees


@router.post("/preview")
def preview_payroll(body: PreviewIn, org: OrgFilter = Depends(), actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Process Payroll > Preview: the payslips a run would make for the filters, month and year, without saving anything."""
    employees = _run_list(body, org, db)
    rows, notes = engine.preview(db, employees, body.year, body.month, body.payroll_setup.strip() if body.payroll_setup not in ("--ALL--",) else "")
    db.rollback()  # a preview changes nothing (the due salary changes it applied to get the run's figures are undone)
    by_id = {e.id: e for e in employees}
    for row in rows:
        employee = by_id[row["employee_id"]]
        row.update(code=employee.code, name=employee.name, details=_details(employee))
    return {"payslips": rows, "notes": notes[:50], "notes_total": len(notes)}


@router.post("/preview/sheet")
def preview_sheet(body: PreviewIn, org: OrgFilter = Depends(), actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> Response:
    """Process Payroll > Download Sheet on a Preview: the Employee Payslip Detail workbook of what a run would make, for checking by hand before anything is saved. The run is worked
    out exactly as Save would and then rolled back, so nothing is stored; payslips already saved for the same people are in the sheet too."""
    employees = _run_list(body, org, db)
    setup = body.payroll_setup.strip() if body.payroll_setup not in ("--ALL--",) else ""
    engine.run(db, employees, body.year, body.month, setup, actor.full_name)
    db.flush()
    by_id = {e.id: e for e in employees}
    stmt = select(Payslip).where(Payslip.employee_id.in_(list(by_id) or [0]), Payslip.year == body.year, Payslip.month == body.month, Payslip.payslip_type == "Salary", Payslip.status != "Rejected")
    if setup:
        stmt = stmt.where(Payslip.payroll_setup == setup)
    slips = list(db.scalars(stmt.order_by(Payslip.id)))
    if not slips:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is nothing to put in the sheet: no payslip would be made for these filters.")
    content = payslip_sheet.build(db, slips, by_id, body.year, body.month, setup, org.single("employee_group"))
    name = payslip_sheet.file_name(db, body.year, body.month, setup, org.single("employee_group"))
    count = len(slips)
    db.rollback()  # a preview changes nothing
    audit.record(db, actor, "export", "payslip_sheet", f"{body.year}-{body.month:02d}", {"rows": count, "preview": True})
    db.commit()
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{name}"'})


class SaveIn(RunIn):
    employee_ids: list[int] = Field(min_length=1, max_length=5000)
    hold_ids: list[int] = Field(default_factory=list, max_length=5000)  # saved on hold
    disburse: bool = False


def _disburse_slips(db: Session, slips: list[Payslip], by: str = "") -> int:
    changed = 0
    for slip in slips:
        if slip.status in engine.APPROVED and not slip.held and not slip.disbursed:
            slip.disbursed = True
            if (person := db.get(Employee, slip.employee_id)) is not None:
                engine.freeze_details(slip, person)  # a later change to the employee never reaches a payslip that was paid
            db.add(PayslipDisbursement(payslip_id=slip.id, employee_id=slip.employee_id, year=slip.year, month=slip.month, payslip_type=slip.payslip_type, action="Disbursed", amount=slip.net, by_name=by))
            notifications.payslip(db, slip.employee_id, f"{calendar.month_abbr[slip.month]} {slip.year}", "disbursed")
            separation.after_disburse(db, slip)
            changed += 1
    return changed


@router.post("/save")
def save_payroll(body: SaveIn, org: OrgFilter = Depends(), actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Process Payroll > Save and Save & Disburse: make the payslips of the chosen employees. Disburse needs the approve permission and pays only payslips that are
    approved (the Employee Payslips approval chain is not skipped), not on hold; the rest wait for their approval."""
    if body.disburse and not access.allows(actor, APPROVE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission {APPROVE}")
    org.exits = True  # the people come from the Preview the login saw (an exit only when Move To FnF = Yes was chosen there)
    allowed = {e.id: e for e in org.employees(db)}
    employees = [allowed[employee_id] for employee_id in dict.fromkeys(body.employee_ids) if employee_id in allowed]
    if not employees:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose at least one employee you can process.")
    setup = body.payroll_setup.strip() if body.payroll_setup not in ("--ALL--",) else ""
    _guard_open(db, actor, _setups_of(db, employees, setup), body.year, body.month)
    made, skipped = engine.run(db, employees, body.year, body.month, setup, actor.full_name)
    holds = set(body.hold_ids)
    for row in made:
        if row.employee_id in holds:
            row.held = True
    db.flush()
    disbursed = _disburse_slips(db, made, actor.full_name) if body.disburse else 0
    audit.record(db, actor, "run", "payroll", f"{body.year}-{body.month:02d}", {"payslips": len(made), "disbursed": disbursed, "held": len([r for r in made if r.held])})
    db.commit()
    return {"saved": len(made), "disbursed": disbursed, "waiting": len(made) - disbursed if body.disburse else 0, "held": len([row for row in made if row.held]), "skipped": skipped[:50], "skipped_total": len(skipped)}

class UnsaveIn(RunIn):
    employee_ids: list[int] = Field(default_factory=list, max_length=5000)  # only these people; empty = the whole payroll the filters reach


@router.post("/unsave")
def unsave_payroll(body: UnsaveIn, org: OrgFilter = Depends(), actor: User = Depends(require("delete:payroll")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Process Payroll > Unsave: take saved payslips back (the whole payroll of the filters, or only the chosen people) so the payroll can be edited and saved again.

    Payslips that are already disbursed stay. Unsave is allowed at any time, also after the lock day."""
    org.inactive = True  # a leaver's payslip is part of the payroll too
    org.exits = True
    allowed = {e.id: e for e in org.employees(db)}
    wanted = set(body.employee_ids) & allowed.keys() if body.employee_ids else set(allowed)
    setup = body.payroll_setup.strip() if body.payroll_setup not in ("--ALL--",) else ""
    slips = [s for s in db.scalars(select(Payslip).where(Payslip.employee_id.in_(list(wanted) or [0]), Payslip.year == body.year, Payslip.month == body.month, Payslip.payslip_type == "Salary"))
             if not setup or s.payroll_setup == setup]
    if not slips:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no saved payslip for these filters and month.")
    unsaved, kept = 0, []  # no lock-day check: HR (`delete:payroll`) may unsave at any time
    for slip in slips:
        employee = allowed[slip.employee_id]
        if slip.disbursed:
            kept.append(f"({employee.code}) {employee.name}: already disbursed")
            continue
        db.delete(slip)
        unsaved += 1
    audit.record(db, actor, "unsave", "payroll", f"{body.year}-{body.month:02d}", {"payslips": unsaved, "kept": len(kept), "people": len(wanted) if body.employee_ids else "all"})
    db.commit()
    return {"unsaved": unsaved, "kept": kept[:50], "kept_total": len(kept)}


class PayslipOut(BaseModel):
    id: int
    employee_id: int
    code: str
    name: str
    details: dict[str, str]
    year: int
    month: int
    payroll_setup: str
    payslip_period: str
    payslip_type: str
    gross: Decimal
    additions: Decimal
    deductions: Decimal
    tax: Decimal
    net: Decimal
    lines: dict[str, Any]
    status: str
    held: bool
    disbursed: bool
    approvals: list[Any]
    created_by: str
    created_at: datetime


def _out(slip: Payslip, employee: Employee) -> PayslipOut:
    employee = engine.as_paid(slip, employee)
    return PayslipOut(
        id=slip.id, employee_id=employee.id, code=employee.code, name=employee.name, details=_details(employee), year=slip.year, month=slip.month,
        payroll_setup=slip.payroll_setup, payslip_period=slip.payslip_period, payslip_type=slip.payslip_type, gross=slip.gross, additions=slip.additions,
        deductions=slip.deductions, tax=slip.tax, net=slip.net, lines=slip.lines or {}, status=slip.status, held=slip.held, disbursed=slip.disbursed,
        approvals=slip.approvals or [], created_by=slip.created_by, created_at=slip.created_at,
    )


@router.get("/payslips", response_model=Page[PayslipOut])
def list_payslips(
    year: int | None = None, month: int | None = None, state: str = Query("", alias="payslip_status"), disburse: str = "", payroll_setup: str = "", payslip_type: str = "",
    move_to_fnf: str = "", request_type: str = "", search: str = "", page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=200),
    org: OrgFilter = Depends(), actor: User = Depends(require(READ)), db: Session = Depends(get_db),
) -> Page[PayslipOut]:
    org.inactive = True  # a payslip outlives the employment: exits (FnF) must stay visible
    org.exits = True  # saved payslips (an FnF one included) stay listed
    employees = {e.id: e for e in org.employees(db)}
    if move_to_fnf in ("Yes", "No"):
        exiting = separation.open_exit_ids(db)
        employees = {i: e for i, e in employees.items() if (i in exiting) is (move_to_fnf == "Yes")}
    needle = search.strip().lower()
    if needle:  # the list's Search box: employee name or code
        employees = {i: e for i, e in employees.items() if needle in e.name.lower() or needle in e.code.lower()}
    stmt = select(Payslip).where(Payslip.employee_id.in_(list(employees) or [0]))
    if year:
        stmt = stmt.where(Payslip.year == year)
    if month:
        stmt = stmt.where(Payslip.month == month)
    if state and state not in ("--ALL--", "ALL"):
        stmt = stmt.where(Payslip.status == state)
    if disburse in ("Yes", "No"):
        stmt = stmt.where(Payslip.disbursed.is_(disburse == "Yes"))
    if request_type == "My Requests":  # Process Payroll > Request Type: the payslips this login made
        stmt = stmt.where(Payslip.created_by == actor.full_name)
    if payroll_setup and payroll_setup != "--ALL--":
        stmt = stmt.where(Payslip.payroll_setup == payroll_setup)
    if payslip_type in ("Salary", "FnF"):
        stmt = stmt.where(Payslip.payslip_type == payslip_type)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0  # the database counts and pages: a call loads one page of payslips, not every payslip ever saved
    chunk = list(db.scalars(stmt.order_by(Payslip.year.desc(), Payslip.month.desc(), Payslip.id).offset((page - 1) * size).limit(size)))
    return Page(items=[_out(slip, employees[slip.employee_id]) for slip in chunk], total=total, page=page, size=size)


@router.get("/payslips/sheet")
def payslip_sheet_file(
    year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12), payroll_setup: str = "", org: OrgFilter = Depends(),
    actor: User = Depends(require(READ)), db: Session = Depends(get_db),
) -> Response:
    """The Employee Payslip Detail workbook (one row per employee, FlowHCM's layout) for the salary payslips of a month that match the filters; rejected payslips are left out."""
    org.inactive = True
    org.exits = True
    employees = {e.id: e for e in org.employees(db)}
    setup = "" if payroll_setup in ("", "--ALL--") else payroll_setup
    stmt = select(Payslip).where(Payslip.employee_id.in_(list(employees)), Payslip.year == year, Payslip.month == month, Payslip.payslip_type == "Salary", Payslip.status != "Rejected")
    if setup:
        stmt = stmt.where(Payslip.payroll_setup == setup)
    starts: dict[str, int] = {}
    slips = [slip for slip in db.scalars(stmt.order_by(Payslip.id)) if not (slip.status == "Pending" and engine.joined_after_period(db, slip, employees[slip.employee_id], starts))]  # nobody who joined after the period
    if not slips:
        month_name = payslip_sheet.MONTHS[month - 1]
        here = db.execute(
            select(Payslip.payroll_setup, func.count()).where(Payslip.employee_id.in_(list(employees)), Payslip.year == year, Payslip.month == month, Payslip.payslip_type == "Salary", Payslip.status != "Rejected").group_by(Payslip.payroll_setup)
        ).all()
        if not here:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"There are no payslips for {month_name} {year}. Run Payroll for that month first.")
        found = ", ".join(f"{name or 'no setup'} ({total})" for name, total in here[:8])
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"There are no payslips for {setup or 'these filters'} in {month_name} {year}. That month has payslips for: {found}.")
    content = payslip_sheet.build(db, slips, employees, year, month, setup, org.single("employee_group"))
    audit.record(db, actor, "export", "payslip_sheet", f"{year}-{month:02d}", {"rows": len(slips)})
    db.commit()
    name = payslip_sheet.file_name(db, year, month, setup, org.single("employee_group"))
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{name}"'})


_unlock_failures: dict[int, list[float]] = {}
_unlock_guard = threading.Lock()
UNLOCK_TRIES, UNLOCK_WINDOW = 5, 600


class PayslipUnlock(BaseModel):
    password: str = Field(max_length=200)


def _readable(db: Session, actor: User, payslip_id: int, token: str | None) -> Payslip:
    """The payslip a login may read: anybody with the payroll permission, or the owner of an approved one, who must have retyped the password (the token of `/unlock`) first."""
    slip = db.get(Payslip, payslip_id)
    own = slip is not None and slip.employee_id == actor.employee_id and slip.status in engine.APPROVED
    if not slip or not (own or access.allows(actor, READ)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payslip not found.")
    if not access.allows(actor, READ) and not payslip_token_matches(token, actor, payslip_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Enter your password to view this payslip.")
    return slip


@router.post("/payslips/{payslip_id}/unlock")
def unlock_payslip(payslip_id: int, body: PayslipUnlock, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, str]:
    """My Payslips > View: the owner retypes their password and gets a short token that opens that one payslip (header `X-Payslip-Token`)."""
    slip = db.get(Payslip, payslip_id)
    if slip is None or slip.employee_id != actor.employee_id or slip.status not in engine.APPROVED:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payslip not found.")
    now = time.monotonic()
    with _unlock_guard:
        recent = [at for at in _unlock_failures.get(actor.id, []) if now - at < UNLOCK_WINDOW]
        _unlock_failures[actor.id] = recent
        if len(recent) >= UNLOCK_TRIES:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong passwords. Try again in a few minutes.")
    if not verify_password(body.password, actor.password_hash):
        with _unlock_guard:
            _unlock_failures.setdefault(actor.id, []).append(now)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Password is incorrect.")
    with _unlock_guard:
        _unlock_failures.pop(actor.id, None)
    audit.record(db, actor, "view", "payslip", payslip_id)
    db.commit()
    return {"token": create_payslip_token(actor, payslip_id)}


@router.get("/payslips/{payslip_id}", response_model=PayslipOut)
def get_payslip(payslip_id: int, actor: User = Depends(current_user), db: Session = Depends(get_db), x_payslip_token: str | None = Header(default=None)) -> PayslipOut:
    slip = _readable(db, actor, payslip_id, x_payslip_token)
    return _out(slip, db.get(Employee, slip.employee_id))  # type: ignore[arg-type]


@router.get("/payslips/{payslip_id}/document")
def get_payslip_document(payslip_id: int, actor: User = Depends(current_user), db: Session = Depends(get_db), x_payslip_token: str | None = Header(default=None)) -> dict:
    """The payslip as a page (logo setup, employee box, Earning / Deduction / Total Years To Date, net payment in words): what the payslip dialog and its print show, the same as the Payslips report."""
    slip = _readable(db, actor, payslip_id, x_payslip_token)
    first, last = att.period_of(att.cycle_start_day(db, slip.payroll_setup), slip.year, slip.month)
    page = reports_payroll.payslip_document(slip, engine.as_paid(slip, db.get(Employee, slip.employee_id)), first, last)  # type: ignore[arg-type]
    # The logo travels with the page: a person reading their own payslip has no right to read Payroll Setup, where the logo is kept.
    logo = db.scalar(select(SettingValue.value).where(SettingValue.screen == f"payroll-setup:{slip.payroll_setup}", SettingValue.field == "payslipLogo"))
    return {**page, "logo": logo or ""}


class Bulk(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)


class BulkDecision(Bulk):
    decision: Literal["Approved", "Rejected", "Reversed"]
    remark: str = Field(default="", max_length=500)


@router.post("/payslips/decision")
def decide_payslips(body: BulkDecision, actor: User = Depends(require(APPROVE)), db: Session = Depends(get_db)) -> dict[str, int]:
    if body.decision in ("Rejected", "Reversed") and not body.remark.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Give a reason for {'rejecting' if body.decision == 'Rejected' else 'reversing'} these payslips.")
    if body.decision == "Reversed":
        return _reverse_payslips(db, actor, body)
    changed = 0
    needed = engine.approval_levels(db)
    for slip in db.scalars(select(Payslip).where(Payslip.id.in_(body.ids))):
        if slip.status != "Pending":
            continue
        approvals = list(slip.approvals or [])
        if body.decision == "Approved" and any(step.get("by") == actor.full_name and step.get("status") == "Approved" for step in approvals):
            continue  # a second approver is needed; the same person cannot approve a payslip twice
        slip.approvals = [*approvals, {"by": actor.full_name, "status": body.decision, "at": datetime.now().strftime("%d-%b-%Y %I:%M %p"), "remark": body.remark.strip()}]
        if body.decision == "Rejected":
            slip.status = "Rejected"
        elif sum(1 for step in slip.approvals if step.get("status") == "Approved") >= needed:
            slip.status = "Approved"
            notifications.payslip(db, slip.employee_id, f"{calendar.month_abbr[slip.month]} {slip.year}", "approved")
            separation.on_fnf_approved(db, slip)
        changed += 1
    audit.record(db, actor, body.decision.lower(), "payslip", "", {"count": changed})
    db.commit()
    return {"changed": changed}


def _reverse_payslips(db: Session, actor: User, body: BulkDecision) -> dict[str, int]:
    """Payslip Approvals > Reverse: an Approved (or Rejected) Salary payslip goes back to Pending so it can be approved again, or Unsaved and run again. Disbursed payslips and final
    settlements (their approval already changed the employee) are left as they are; the approvals before are kept in `lines.reversed`; a closed payroll needs `approve:payrollunlock`."""
    slips = [s for s in db.scalars(select(Payslip).where(Payslip.id.in_(body.ids))) if s.payslip_type == "Salary" and s.status != "Pending" and not s.disbursed]
    for key in {(s.payroll_setup, s.year, s.month) for s in slips}:
        _guard_open(db, actor, {key[0]}, key[1], key[2])
    when = datetime.now().strftime("%d-%b-%Y %I:%M %p")
    for slip in slips:
        history = [*((slip.lines or {}).get("reversed") or []), {"by": actor.full_name, "at": when, "was": slip.status, "remark": body.remark.strip(), "approvals": slip.approvals or []}]
        slip.lines = {**(slip.lines or {}), "reversed": history}
        slip.status, slip.approvals = "Pending", []
    audit.record(db, actor, "reverse", "payslip", "", {"count": len(slips)})
    db.commit()
    return {"changed": len(slips)}


@router.post("/payslips/disburse")
def disburse(body: Bulk, actor: User = Depends(require(APPROVE)), db: Session = Depends(get_db)) -> dict[str, int]:
    changed = _disburse_slips(db, list(db.scalars(select(Payslip).where(Payslip.id.in_(body.ids)))), actor.full_name)
    audit.record(db, actor, "disburse", "payslip", "", {"count": changed})
    db.commit()
    return {"changed": changed}


class ReverseDisbursementIn(Bulk):
    remark: str = Field(default="", max_length=500)


@router.post("/payslips/reverse-disbursement")
def reverse_disbursement(body: ReverseDisbursementIn, actor: User = Depends(require(APPROVE)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Process Payroll > Reverse Disbursement: the payslip is not disbursed any more, so it leaves the saved list and the employee is back on the Run Payroll list (the payslip is
    taken away like Unsave, to be calculated again with the employee's current details and salary). The ledger keeps the Disbursed and Reversed rows. Final settlements stay as they are
    (their disbursement closed the exit); a closed payroll needs `approve:payrollunlock`."""
    slips = [s for s in db.scalars(select(Payslip).where(Payslip.id.in_(body.ids))) if s.disbursed]
    kept = [s for s in slips if s.payslip_type != "Salary"]
    slips = [s for s in slips if s.payslip_type == "Salary"]
    for key in {(s.payroll_setup, s.year, s.month) for s in slips}:
        _guard_open(db, actor, {key[0]}, key[1], key[2])
    for slip in slips:
        db.add(PayslipDisbursement(payslip_id=slip.id, employee_id=slip.employee_id, year=slip.year, month=slip.month, payslip_type=slip.payslip_type, action="Reversed", amount=slip.net, by_name=actor.full_name, remark=body.remark.strip()))
        db.delete(slip)
    audit.record(db, actor, "reverse_disbursement", "payslip", "", {"count": len(slips), "ids": [s.id for s in slips][:50]})
    db.commit()
    return {"changed": len(slips), "kept": len(kept)}


@router.get("/disbursements")
def disbursement_ledger(employee_id: int | None = None, year: int | None = None, month: int | None = None, actor: User = Depends(require(READ)), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """The disbursement ledger by employee and month (a reversed payslip no longer exists, so its history is found here)."""
    stmt = select(PayslipDisbursement).order_by(PayslipDisbursement.id)
    for column, value in ((PayslipDisbursement.employee_id, employee_id), (PayslipDisbursement.year, year), (PayslipDisbursement.month, month)):
        if value:
            stmt = stmt.where(column == value)
    return [{"id": r.id, "payslip_id": r.payslip_id, "employee_id": r.employee_id, "year": r.year, "month": r.month, "action": r.action, "amount": str(r.amount), "by": r.by_name, "remark": r.remark,
             "at": r.created_at.strftime("%d-%b-%Y %I:%M %p")} for r in db.scalars(stmt.limit(500))]


@router.get("/payslips/{payslip_id}/disbursements")
def payslip_disbursements(payslip_id: int, actor: User = Depends(require(READ)), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """The disbursement ledger of one payslip: each Disbursed / Reversed with who, when and the amount (oldest first)."""
    rows = db.scalars(select(PayslipDisbursement).where(PayslipDisbursement.payslip_id == payslip_id).order_by(PayslipDisbursement.id))
    return [{"id": r.id, "action": r.action, "amount": str(r.amount), "by": r.by_name, "remark": r.remark, "at": r.created_at.strftime("%d-%b-%Y %I:%M %p")} for r in rows]


@router.delete("/payslips/{payslip_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_payslip(payslip_id: int, actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> None:
    slip = db.get(Payslip, payslip_id)
    if not slip:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payslip not found.")
    _guard_open(db, actor, {slip.payroll_setup}, slip.year, slip.month)
    if slip.status in engine.APPROVED:
        raise HTTPException(status.HTTP_409_CONFLICT, "An approved payslip cannot be deleted. Use Unsave while the payroll is open.")
    if slip.payslip_type == "FnF":
        separation.update_exit(db, (slip.lines or {}).get("exitId", ""), settlement="Not Run")  # the exit can be settled again
    db.delete(slip)
    audit.record(db, actor, "delete", "payslip", payslip_id)
    db.commit()


@router.get("/my-payslips", response_model=list[PayslipOut])
def my_payslips(actor: User = Depends(current_user), db: Session = Depends(get_db)) -> list[PayslipOut]:
    if not actor.employee_id:
        return []
    employee = db.get(Employee, actor.employee_id)
    stmt = select(Payslip).where(Payslip.employee_id == actor.employee_id, Payslip.status.in_(engine.APPROVED)).order_by(Payslip.year.desc(), Payslip.month.desc())
    return [_out(slip, employee) for slip in db.scalars(stmt)] if employee else []


# ---- balances for the request side panels -------------------------------------------------------------------------


class Balances(BaseModel):
    pf_balance: Decimal
    gratuity_balance: Decimal
    monthly_gross: Decimal
    loans: list[dict[str, Any]]


@router.get("/balances/{employee_id}", response_model=Balances)
def balances(employee_id: int, _: User = Depends(require(READ)), db: Session = Depends(get_db)) -> Balances:
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee_id))
    gross = salary.monthly_gross if salary else Decimal(0)
    pf = Decimal(0)
    for cells in engine._records_for(db, "payroll-opening-pf", employee):
        pf += engine.money(cells[3] if len(cells) > 3 else 0) + engine.money(cells[4] if len(cells) > 4 else 0)
    for slip in db.scalars(select(Payslip).where(Payslip.employee_id == employee_id, Payslip.status.in_(engine.APPROVED))):
        for label, amount in [*(slip.lines or {}).get("deductions", []), *(slip.lines or {}).get("employer", [])]:
            if "Provident Fund" in str(label):
                pf += engine.money(amount)
    for item in engine.approved_requests(db, "profit-fund", employee_id):
        pf += engine.money(item.values.get("Amount"))
    for item in engine.approved_requests(db, "pf-withdrawal", employee_id):
        pf -= engine.money(item.values.get("Amount"))
    # Gratuity: one month of basic (setup basic %, gratuity percentage) per completed year of service, less withdrawals.
    config = engine.settings(db, salary.payroll_setup) if salary else {}
    gratuity = Decimal(0)
    joined = leave_service.parse_day(employee.joining_date)
    if salary and joined and config.get("gratuityEnabled") == "Yes":
        basic = gross * engine.money(config.get("basicPercent") or 100) / 100
        months = (date.today().year - joined.year) * 12 + date.today().month - joined.month
        months -= int(engine.money(config.get("gratuityAfterMonths")))
        gratuity = max(Decimal(0), basic * engine.money(config.get("gratuityPercent") or 100) / 100 * Decimal(max(months, 0)) / 12)
    for item in engine.approved_requests(db, "gratuity-withdrawal", employee_id):
        gratuity -= engine.money(item.values.get("Amount"))
    loans = []
    for item in engine.approved_requests(db, "loan-request", employee_id):
        repaid = engine._loan_repaid(db, employee_id, item.id, (9999, 12))
        amount = engine.money(item.values.get("LoanAmount"))
        loans.append({"id": item.id, "title": item.values.get("Title", ""), "date": item.values.get("LoanDate", ""), "amount": str(amount), "repaid": str(repaid), "pending": str(amount - repaid)})
    return Balances(pf_balance=engine.r2(pf), gratuity_balance=engine.r2(max(gratuity, Decimal(0))), monthly_gross=gross, loans=loans[-10:])


# ---- Process Salary Distribution ----------------------------------------------------------------------------------


class DistributionIn(BaseModel):
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)


@router.post("/distribution/preview")
def distribution_preview(body: DistributionIn, org: OrgFilter = Depends(), _: User = Depends(require(READ)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Each employee's net salary of the month split by their Salary Distribution lines (station : percent)."""
    errors, rows = [], []
    for employee in org.employees(db):
        slip = db.scalar(select(Payslip).where(Payslip.employee_id == employee.id, Payslip.year == body.year, Payslip.month == body.month, Payslip.payslip_type == "Salary"))
        lines = engine._records_for(db, "payroll-salary-distribution", employee)
        if not lines:
            errors.append(f"({employee.code}) {employee.name} Salary Distribution doesn't exist")
            continue
        split = [str(item) for item in (lines[0][1] if len(lines[0]) > 1 and isinstance(lines[0][1], list) else [])]
        shares = sum((engine.money(line.partition(":")[2]) for line in split), Decimal(0))
        if shares != 100:
            errors.append(f"({employee.code}) {employee.name} Salary Distribution adds up to {shares.normalize():f}%, it must be 100%")
            continue
        total = slip.net if slip else Decimal(0)
        parts = []
        for line in split:
            station, _, percent = line.partition(":")
            parts.append({"station": station.strip(), "percent": str(engine.money(percent)), "amount": str(engine.r2(total * engine.money(percent) / 100))})
        rows.append({"employee_id": employee.id, "code": employee.code, "name": employee.name, "details": _details(employee), "parts": parts,
                     "total": str(total), "payslip": bool(slip)})
    return {"errors": errors, "rows": rows, "month": calendar.month_name[body.month], "year": body.year}


# ---- Bank advice (the file the bank takes to pay salaries) -------------------------------------------------------------


@router.get("/bank-advice")
def bank_advice_preview(year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12), employee_group: str = "", label: str = "", entity: str = "", org: OrgFilter = Depends(),
                        _: User = Depends(require(READ)), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Who the bank file would pay (and who is left out, with the reason) for a month."""
    rows, skipped = bank_advice.build(db, year, month, org.employees(db), employee_group, label, entity)
    return {"rows": rows, "skipped": skipped, "total": str(sum((Decimal(r["amount"]) for r in rows), Decimal(0))), "label": bank_advice.label_of(employee_group, label, year, month)}


@router.get("/bank-advice/file")
def bank_advice_file(year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12), employee_group: str = "", label: str = "", entity: str = "", org: OrgFilter = Depends(),
                     actor: User = Depends(require(READ)), db: Session = Depends(get_db)) -> Response:
    rows, _ = bank_advice.build(db, year, month, org.employees(db), employee_group, label, entity)
    if not rows:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nobody can be paid by bank for these filters.")
    audit.record(db, actor, "export", "bank_advice", f"{year}-{month}", {"rows": len(rows)})
    db.commit()
    name = f"IBFT-Payroll{calendar.month_name[month]}-{str(year)[2:]}-{date.today():%Y%m%d}.csv"
    return Response(bank_advice.to_csv(rows), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/allowance-change-export")
def allowance_change_export(_: User = Depends(require(READ)), db: Session = Depends(get_db)) -> Response:
    """Every employee's recurring allowances with an empty NewAmount column: fill it in and upload it as Salary Changes."""
    import csv
    import io
    import re

    from app.models import ListRecord
    from app.services import safe_zip

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["EmployeeCode", "EmployeeName", "Title", "AllowanceType", "CurrentAmount", "NewAmount", "Description"])
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == "payroll-recurring-allowance", ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        cells = [*(row.cells or []), "", "", "", "", ""]
        who = re.match(r"^(.*)\(([^()]+)\)\s*$", str(cells[0]))
        writer.writerow(safe_zip.csv_row([who.group(2) if who else "", (who.group(1) if who else str(cells[0])).strip(), cells[1], cells[2], cells[3], "", ""]))
    return Response(out.getvalue().encode("utf-8-sig"), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="AllowanceChange.csv"'})

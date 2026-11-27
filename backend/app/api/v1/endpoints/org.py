import re
import secrets
from datetime import date
from typing import Any
from io import BytesIO

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import require, require_any
from app.core.config import get_settings
from app.core.security import create_setup_token, hash_password
from app.db.session import get_db
from app.services import employer_banks
from app.models import Announcement, Department, Employee, EmployeeSalary, ListRecord, Poll, PollVote, User
from sqlalchemy.orm import object_session
from app.services import payroll as payroll_engine
from app.schemas.common import Page
from app.schemas.hr import (
    AnnouncementIn,
    AnnouncementOut,
    DepartmentIn,
    DepartmentOut,
    EmployeeFlags,
    EmployeeIn,
    EmployeeOut,
    PasswordLink,
    PasswordLinkRequest,
    PollIn,
    PollOut,
    PollStatus,
    PollVoteIn,
)
from app.services import access, audit, data_quality, employee_delete, letters, notifications, upload_templates, xlsx_import, mailer
from app.services import leave as leave_service
from app.services import access, leave_quota, polls as polls_service, positions as positions_service
from app.services import rehire as rehire_service
from app.services import scope

router = APIRouter(tags=["organization"])


def _employee_out(employee: Employee, viewer: User, detail: bool = False) -> EmployeeOut:
    """Hide ID numbers and the personal/banking profile from roles that may not read sensitive data."""
    data = EmployeeOut.model_validate(employee)
    data.department_name = employee.department.name if employee.department else None
    stored = employee.profile or {}
    data.watch = stored.get("_watch") or "Whitelist"
    data.has_documents = bool(stored.get("_documents"))
    data.has_assets = bool(stored.get("_assets"))
    if not access.allows(viewer, "read:sensitive"):
        data.cnic = data.emirates_id = ""
        data.profile = None
        if employee.id != viewer.employee_id and not access.allows(viewer, "write:employee"):
            data.birthday = data.anniversary = data.username = ""  # a colleague's date of birth and e-mail are personal details too; one's own record keeps them
    elif not detail:
        data.profile = None  # the profile is large; lists only carry it on request
    else:
        salary = _salary_for_form(employee, (data.profile or {}).get("_salary"))
        if salary:
            data.profile = {**(data.profile or {}), "_salary": salary}
    return data


def _salary_for_form(employee: Employee, saved) -> dict:
    """The Salary Information step shows the employee's Salary Setup (employee_salaries) when the form itself holds no salary yet, so an imported salary is not blank there."""
    current = dict(saved) if isinstance(saved, dict) else {}
    if str(current.get("monthly") or "").strip():
        return current
    session = object_session(employee)
    row = session.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee.id)) if session is not None else None
    if row is None:
        return current
    return {**current, "payroll": row.payroll_setup, "type": row.salary_type, "monthly": f"{row.monthly_gross:.2f}".rstrip("0").rstrip(".")}


def _sync_salary(db: Session, employee: Employee, actor: User) -> None:
    """The Salary Information step of the employee form writes the Salary Setup (employee_salaries) as well, so Process Payroll finds the salary.
    A payroll setup named on the form that does not exist yet is created, as the imports do for a new employee group."""
    raw = (employee.profile or {}).get("_salary")
    if not isinstance(raw, dict):
        return
    monthly = payroll_engine.money(raw.get("monthly"))
    setup = str(raw.get("payroll") or "").strip()
    if monthly <= 0 or not setup:
        return
    known = {str(r.cells[0]) for r in db.scalars(select(ListRecord).where(ListRecord.screen == "catalog-payroll-setup", ListRecord.is_deleted.is_(False))) if r.cells}
    if setup not in known:
        db.add(ListRecord(screen="catalog-payroll-setup", cells=[setup], status="Active", created_by=actor.full_name))
    row = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee.id))
    if row is None:
        row = EmployeeSalary(employee_id=employee.id, payroll_setup=setup, monthly_gross=monthly, details={})
        db.add(row)
    details = dict(row.details or {})
    details.setdefault("asOf", date.today().isoformat())
    row.payroll_setup, row.salary_type, row.monthly_gross = setup, str(raw.get("type") or "Monthly Salary"), monthly
    row.details, row.modified_by = details, actor.full_name


BANK_FIELDS = (("Bank", "bank"), ("AccountNo", "accountNo"), ("AccountTitle", "accountTitle"), ("BranchCode", "branchCode"))


def _sync_bank(db: Session, employee: Employee, before: dict, actor: User) -> None:
    """Bank Information of the employee form is what the bank sheets must pay to, and they read the salary record first: a field this save changes is written there too.
    A field left as it was, or emptied, changes nothing, so saving the form for another reason never replaces what Salary Setup or a finance upload holds."""
    now = employee.profile or {}
    changed = {key: str(now.get(name) or "").strip() for name, key in BANK_FIELDS
               if str(now.get(name) or "").strip() and str(now.get(name) or "").strip() != str(before.get(name) or "").strip()}
    row = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee.id)) if changed else None
    if row is None:
        return
    if "bank" in changed:
        changed["bank"] = employer_banks.employee_bank(changed["bank"])
    updated = [key for key, value in changed.items() if str((row.details or {}).get(key) or "") != value]
    if updated:
        row.details, row.modified_by = {**(row.details or {}), **changed}, actor.full_name
        audit.record(db, actor, "update", "salary", employee.id, {"bank_details_from_employee_form": updated})  # which fields, never the account number


# ---- departments ----------------------------------------------------------------------------------------------------


@router.get("/departments", response_model=list[DepartmentOut])
def list_departments(_: User = Depends(require("read:department")), db: Session = Depends(get_db)) -> list[Department]:
    return list(db.scalars(select(Department).order_by(Department.name)))


def _department_clash(db: Session, body: DepartmentIn, own_id: int | None = None) -> None:
    """Names are unique ignoring case; a code (when given) is unique too."""
    for other in db.scalars(select(Department)):
        if other.id == own_id:
            continue
        if other.name.strip().lower() == body.name.strip().lower():
            raise HTTPException(status.HTTP_409_CONFLICT, "A department with that name already exists.")
        if body.code.strip() and other.code.strip().lower() == body.code.strip().lower():
            raise HTTPException(status.HTTP_409_CONFLICT, "A department with that code already exists.")


@router.post("/departments", response_model=DepartmentOut, status_code=status.HTTP_201_CREATED)
def create_department(body: DepartmentIn, actor: User = Depends(require("write:department")), db: Session = Depends(get_db)) -> Department:
    _department_clash(db, body)
    department = Department(**body.model_dump(), created_by=actor.full_name)
    db.add(department)
    db.flush()
    audit.record(db, actor, "create", "department", department.id, {"name": department.name})
    db.commit()
    return department


@router.put("/departments/{department_id}", response_model=DepartmentOut)
def update_department(department_id: int, body: DepartmentIn, actor: User = Depends(require("write:department")), db: Session = Depends(get_db)) -> Department:
    department = db.get(Department, department_id)
    if not department:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found.")
    _department_clash(db, body, department_id)
    for key, value in body.model_dump().items():
        setattr(department, key, value)
    department.modified_by = actor.full_name
    audit.record(db, actor, "update", "department", department.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A department with that name already exists.") from None
    return department


@router.delete("/departments/{department_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_department(department_id: int, actor: User = Depends(require("delete:department")), db: Session = Depends(get_db)) -> None:
    department = db.get(Department, department_id)
    if not department:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Department not found.")
    if db.scalar(select(func.count()).select_from(Employee).where(Employee.department_id == department_id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Department still has employees. Move them first.")
    audit.record(db, actor, "delete", "department", department.id, {"name": department.name})
    db.delete(department)
    db.commit()


# ---- employees ------------------------------------------------------------------------------------------------------


def _visible_ids(db: Session, viewer: User) -> set[int] | None:
    """Who the login may see in the employee list: everybody for the HR side (add / edit employees, or decide requests), else the person and everybody who reports to them, directly or through others
    (`reports_to` holds "Name (code)"). None means no limit."""
    if access.allows(viewer, "write:employee") or access.allows(viewer, "approve:request"):
        return None
    if not viewer.employee_id:
        return None  # a login that is not an employee (the read-only developer login) is not a User-role login
    me = db.get(Employee, viewer.employee_id)
    if not me:
        return set()
    people = list(db.execute(select(Employee.id, Employee.code, Employee.reports_to)))
    children: dict[str, list[int]] = {}
    for pid, _code, boss in people:
        match = re.search(r"\(([^()]+)\)\s*$", boss or "")
        if match:
            children.setdefault(match.group(1).strip(), []).append(pid)
    codes = {pid: code for pid, code, _boss in people}
    seen, queue = {me.id}, [me.id]
    while queue:
        for child in children.get(codes[queue.pop()], []):
            if child not in seen:
                seen.add(child)
                queue.append(child)
    return seen


@router.get("/employees", response_model=Page[EmployeeOut])
def list_employees(
    q: str = "",
    department_id: int | None = None,
    account_status: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(25, ge=1, le=200),
    viewer: User = Depends(require("read:employee")),
    db: Session = Depends(get_db),
) -> Page[EmployeeOut]:
    stmt = select(Employee)
    visible = _visible_ids(db, viewer)
    if visible is not None:
        stmt = stmt.where(Employee.id.in_(visible))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Employee.name.ilike(like), Employee.code.ilike(like), Employee.username.ilike(like)))
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if account_status:
        stmt = stmt.where(Employee.account_status == account_status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Employee.name).offset((page - 1) * size).limit(size)).all()
    return Page(items=[_employee_out(row, viewer) for row in rows], total=total, page=page, size=size)


@router.get("/employees/export")
def export_employees(
    status_filter: str | None = Query(None, alias="status"),
    blank: bool = False,
    _: User = Depends(require("read:sensitive")),
    db: Session = Depends(get_db),
) -> Response:
    """The employee template workbook (the same layout the import reads), for HR roles only.
    `blank=true` gives just the header row, to fill in and upload."""
    stmt = select(Employee).order_by(Employee.code)
    if status_filter:
        stmt = stmt.where(Employee.account_status == status_filter)
    employees = [] if blank else list(db.scalars(stmt))
    code_by_name = {e.name: e.code for e in db.scalars(select(Employee))}
    content = xlsx_import.employees_workbook(employees, code_by_name)
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="EmployeeTemplate.xlsx"'},
    )


MAX_UPLOAD_BYTES = 8 * 1024 * 1024


@router.post("/employees/import")
async def import_employees(
    file: UploadFile,
    actor: User = Depends(require("write:employee")),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Upsert employees (by employee code) from an employee-template workbook. Reports counts only."""
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The file is larger than 8 MB.")
    try:
        rows = xlsx_import.read_rows(BytesIO(content))
        if xlsx_import.kind_of(rows) != "employees":
            raise ValueError("not an employee template")
    except Exception:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That file is not an employee template (.xlsx with an EmployeeCode column).") from None
    column = next((index for index, cell in enumerate(rows[xlsx_import.header_at(rows, "EmployeeCode")]) if str(cell).strip() == "RoleTemplate"), None)
    for template in {str(row[column]).strip() for row in rows[xlsx_import.header_at(rows, "EmployeeCode") + 1:] if column is not None and len(row) > column and row[column]}:
        _check_template_hand_out(db, actor, template)  # a workbook cannot give a Role Template that carries access either
    try:
        summary = xlsx_import.import_employees(db, rows)
    except Exception:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The workbook could not be imported. Check the column values and try again.") from None
    audit.record(db, actor, "import", "employee", "", summary)
    db.commit()
    return summary


@router.post("/employees/import/{kind}")
async def import_employee_kind(
    kind: str,
    file: UploadFile,
    actor: User = Depends(require("write:employee")),
    db: Session = Depends(get_db),
) -> dict:
    """The other employee workbooks: Employee Specific, Rehire, Assets, Dependants, Education and Work History.

    Every row is matched to an employee (by EmployeeCode, or by CNIC for a rehire). Rows that cannot be used are listed in
    ``problems`` and the rest are saved."""
    spec = xlsx_import.KINDS.get(kind)
    if not spec:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown upload type.")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    try:
        table = upload_templates.read_table(file.filename or "", content)
    except upload_templates.UploadError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from None
    required = {"rehire": "CnicNo"}.get(kind, "EmployeeCode")
    if required not in [str(cell).strip() for cell in table[0]]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"The header row must include {required}. Download the sample template.")
    try:
        summary = spec[0](db, table)
    except Exception:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The workbook could not be imported. Check the column values and try again.") from None
    audit.record(db, actor, "import", "employee", kind, {key: value for key, value in summary.items() if key != "problems"})
    db.commit()
    return summary


# ---- positions and headcount ----------------------------------------------------------------------------------------


class PositionIn(BaseModel):
    designation: str = Field(min_length=1, max_length=160)
    department: str = Field(default="", max_length=160)
    employee_group: str = Field(default="", max_length=160)
    station: str = Field(default="", max_length=160)
    headcount: int = Field(default=1, ge=0, le=100000)
    notes: str = Field(default="", max_length=500)


def _position(db: Session, position_id: int) -> ListRecord:
    row = db.get(ListRecord, position_id)
    if not row or row.screen != positions_service.SCREEN or row.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Position not found.")
    return row


def _clash(db: Session, cells: list, ignore: int | None = None) -> None:
    if any(row.id != ignore and positions_service.same_position(positions_service._cells(row), cells) for row in positions_service.rows(db)):
        raise HTTPException(status.HTTP_409_CONFLICT, "That position already exists.")


@router.get("/positions")
def list_positions(_: User = Depends(require("read:department")), db: Session = Depends(get_db)) -> dict:
    """Every position with its approved headcount, the people in it and the vacancies left."""
    return positions_service.summary(db)


@router.post("/positions", status_code=status.HTTP_201_CREATED)
def create_position(body: PositionIn, actor: User = Depends(require("write:department")), db: Session = Depends(get_db)) -> dict:
    cells = positions_service.to_cells(body.designation, body.department, body.employee_group, body.station, body.headcount, body.notes)
    _clash(db, cells)
    db.add(ListRecord(screen=positions_service.SCREEN, cells=cells, status="Active", created_by=actor.full_name))
    audit.record(db, actor, "create", "position", body.designation)
    db.commit()
    return positions_service.summary(db)


@router.put("/positions/{position_id}")
def update_position(position_id: int, body: PositionIn, actor: User = Depends(require("write:department")), db: Session = Depends(get_db)) -> dict:
    row = _position(db, position_id)
    cells = positions_service.to_cells(body.designation, body.department, body.employee_group, body.station, body.headcount, body.notes)
    _clash(db, cells, ignore=row.id)
    row.cells = cells
    audit.record(db, actor, "update", "position", position_id)
    db.commit()
    return positions_service.summary(db)


@router.delete("/positions/{position_id}")
def delete_position(position_id: int, actor: User = Depends(require("delete:department")), db: Session = Depends(get_db)) -> dict:
    row = _position(db, position_id)
    row.is_deleted = True
    audit.record(db, actor, "delete", "position", position_id)
    db.commit()
    return positions_service.summary(db)


@router.get("/employees/next-code")
def next_employee_code(_: User = Depends(require("read:employee")), db: Session = Depends(get_db)) -> dict[str, str]:
    """The code a new employee would get (shown on the Add Employee form)."""
    return {"code": rehire_service.next_code(db)}


@router.get("/employees/former")
def former_employees(q: str = "", actor: User = Depends(require_any("write:employee", "read:sensitive")), db: Session = Depends(get_db)) -> list[dict]:
    """Rehire search: every inactive employee, found by code, name, CNIC or phone number, for every login that may rehire (`write:employee`) or see personal details.

    A login without `read:sensitive` finds people by code and name only and gets no CNIC or phone number back."""
    return rehire_service.search(db, q, sensitive=access.allows(actor, "read:sensitive"))


class RehireIn(BaseModel):
    changes: dict[str, Any] = Field(default_factory=dict)


@router.post("/employees/{employee_id}/rehire", response_model=EmployeeOut, status_code=status.HTTP_201_CREATED)
def rehire_employee(employee_id: int, body: RehireIn, actor: User = Depends(require("write:employee")), db: Session = Depends(get_db)) -> EmployeeOut:
    """Bring a former employee back as a new record with a new employee code; the old record and its history stay."""
    former = db.get(Employee, employee_id)
    if not former:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if body.changes.get("department_id") is not None:
        _check_department(db, body.changes["department_id"])
    try:
        employee = rehire_service.rehire(db, former, body.changes)
    except ValueError as problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(problem)) from None
    audit.record(db, actor, "create", "employee", employee.id, {"code": employee.code, "changes": [{"type": "Employee Rehired", "from": former.code, "to": employee.code}]})
    db.commit()
    db.refresh(employee)
    return _employee_out(employee, actor, detail=True)


@router.get("/employees/{employee_id}", response_model=EmployeeOut)
def get_employee(employee_id: int, viewer: User = Depends(require("read:employee")), db: Session = Depends(get_db)) -> EmployeeOut:
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    visible = _visible_ids(db, viewer)
    if visible is not None and employee.id not in visible:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    return _employee_out(employee, viewer, detail=True)


def _check_identity(db: Session, employee: Employee | None, body: EmployeeIn) -> None:
    """A CNIC or mobile number being saved must be well formed, and the CNIC must not belong to somebody else.
    Codes are numbers, names have no digits, and an employee must be at least 18 (checked on the values that change)."""
    profile = body.profile or {}
    changed = lambda value, old: value is not None and str(value).strip() and str(value).strip() != (old or "")  # noqa: E731
    if employee is not None and changed(body.code, employee.code) and not data_quality.valid_code(body.code):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The employee code must be a number (digits and dashes only, for example 21-10-1420).")
    if employee is not None and changed(body.punch, employee.punch) and not data_quality.valid_code(body.punch):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The punch code must be a number.")
    if changed(body.name, employee.name if employee else None) and not data_quality.valid_person_name(body.name):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The employee name can only have letters.")
    for key, label in (("FirstName", "First Name"), ("LastName", "Last Name"), ("FatherName", "Father Name")):
        if changed(profile.get(key), (employee.profile or {}).get(key) if employee else None) and not data_quality.valid_person_name(str(profile[key])):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{label} can only have letters.")
    if changed(body.birthday, employee.birthday if employee else None):
        born = data_quality.birth_date(body.birthday)
        if born is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pick the date of birth from the calendar.")
        if data_quality.age_on(born, date.today()) < 18:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"The employee must be at least 18 years old (born {born:%d-%b-%Y}).")
    if body.cnic and data_quality.valid_cnic(body.cnic):
        body.cnic = data_quality.dashed_cnic(body.cnic)
    mobile = profile.get("MobileNo") if body.profile else None
    mobile = mobile if isinstance(mobile, str) and (employee is None or mobile != (employee.profile or {}).get("MobileNo")) else None
    problem = data_quality.identity_problem(db, employee, body.cnic, mobile)
    if problem:
        raise HTTPException(status.HTTP_409_CONFLICT if "already belongs" in problem else status.HTTP_422_UNPROCESSABLE_ENTITY, problem)


def _code_taken(db: Session, code: str, except_id: int | None = None) -> bool:
    """Whether an employee has this code. A Core select: a login limited to some entities must still see the codes of the other entities (the column is unique across all of them)."""
    table = Employee.__table__.c
    stmt = select(table.id).where(table.code == code)
    return db.scalar(stmt.where(table.id != except_id) if except_id is not None else stmt) is not None


def _check_template_hand_out(db: Session, actor: User, template: str) -> None:
    """A Role Template that carries access (one edited on the Employee Role screen, or the built-in one with a permission set of its own) can only be given by
    somebody who manages access and holds those permissions: the template name alone gives the login what the template has."""
    carries = access.stored_template(db, template) is not None or (template or "").strip().lower() in access.OWN_PERMISSIONS
    if carries and not (access.allows(actor, "write:access") and access.may_hand_out(actor, access.template_permissions(db, template))):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only somebody who can manage roles and permissions can give this Role Template.")


def _check_department(db: Session, department_id: int | None) -> None:
    if department_id is not None and not db.get(Department, department_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "department_id does not exist.")


@router.post("/employees", response_model=EmployeeOut, status_code=status.HTTP_201_CREATED)
def create_employee(body: EmployeeIn, actor: User = Depends(require("write:employee")), db: Session = Depends(get_db)) -> EmployeeOut:
    if body.code.strip() and not data_quality.valid_code(body.code):  # a typed code must be a number; a generated one follows the existing series
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The employee code must be a number (digits and dashes only, for example 21-10-1420).")
    if body.punch.strip() and not data_quality.valid_code(body.punch):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The punch code must be a number.")
    if not body.code.strip():
        body.code = rehire_service.next_code(db)  # no code typed: the next one is generated
    body.code = body.code.strip()
    if not body.punch.strip():
        body.punch = body.code
    if _code_taken(db, body.code):
        raise HTTPException(status.HTTP_409_CONFLICT, "An employee with that code already exists.")
    _check_identity(db, None, body)
    _check_department(db, body.department_id)
    scope.require_group(actor, body.employee_group)
    _check_template_hand_out(db, actor, body.role_name)
    login_email = body.username.strip().lower()
    if body.login_password:
        if "@" not in login_email:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Enter the official email to create a login for this employee.")
        if db.scalar(select(User).where(User.email == login_email)):
            raise HTTPException(status.HTTP_409_CONFLICT, "That email already has a login.")
    employee = Employee(**body.model_dump(exclude={"login_password"}))
    employee.created_by = employee.modified_by = actor.full_name
    db.add(employee)
    try:
        db.flush()
    except IntegrityError:  # somebody saved the same code a moment ago
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "An employee with that code already exists.") from None
    _sync_salary(db, employee, actor)
    _sync_bank(db, employee, {}, actor)
    if not body.login_password and not db.scalar(select(User.id).where(User.email == login_email)):
        access.ensure_default_login(db, employee)  # a User-role employee gets the default password when none was typed
    if body.login_password:
        db.add(User(email=login_email, full_name=employee.name, role=access.role_from_permissions(access.template_permissions(db, employee.role_name)) if access.allows(actor, "write:access") else "employee", employee_id=employee.id, password_hash=hash_password(body.login_password), is_active=True))
    audit.record(db, actor, "create", "employee", employee.id, {"code": employee.code, "changes": [{"type": "Employee OnBoard", "from": "--", "to": employee.joining_date or "--"}]})
    db.commit()
    db.refresh(employee)
    return _employee_out(employee, actor)


def _sync_login(db: Session, actor: User, employee: Employee, old_username: str, password: str) -> None:
    """Edit Employee changes the person's login with them: a new User Name (the official email) moves the login to that address (it must be free, and the login must have no more
    access than the editor, so a mailbox cannot be swapped under a powerful login), and a typed password sets a new one or creates the login (that needs `write:user`, like Reset Password).
    Saving the form without touching the User Name or the password never reaches a login."""
    email = (employee.username or "").strip().lower()
    renamed = email != (old_username or "").strip().lower()
    if not renamed and not password:
        return
    from app.api.v1.endpoints.auth import _developer_only, _may_manage  # imported late: that module is not needed until a login is touched

    user = db.scalar(select(User).where(User.employee_id == employee.id))
    if user is None:
        if not password:
            return  # no login to move; the employee's email is just a contact address
        if not access.allows(actor, "write:user"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You need permission to manage logins to create one.")
        if "@" not in email:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Enter the official email: it is the login name.")
        if db.scalar(select(User.id).where(User.email == email)):
            raise HTTPException(status.HTTP_409_CONFLICT, "A login with that email already exists.")
        role = access.role_from_permissions(access.template_permissions(db, employee.role_name)) if access.allows(actor, "write:access") else "employee"
        db.add(User(email=email, full_name=employee.name, role=role, employee_id=employee.id, password_hash=hash_password(password), is_active=True))
        audit.record(db, actor, "create", "user", email, {"role": role, "because": "set from Edit Employee"})
        return
    if password and not access.allows(actor, "write:user"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Changing a password needs permission to manage logins.")
    _developer_only(actor, target=user)
    _may_manage(actor, access.permissions_of(db, user))
    if renamed and user.email != email:
        if "@" not in email:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The User Name must be an email address.")
        if db.scalar(select(User.id).where(User.email == email, User.id != user.id)):
            raise HTTPException(status.HTTP_409_CONFLICT, "A login with that email already exists.")
        user.email = email
        audit.record(db, actor, "update", "user", user.id, {"email": email, "because": "User Name changed in Edit Employee"})
    if password:
        user.password_hash = hash_password(password)  # a token belongs to the password it was issued for, so this ends their open sessions
        audit.record(db, actor, "reset_password", "user", user.id)


@router.put("/employees/{employee_id}", response_model=EmployeeOut)
def update_employee(employee_id: int, body: EmployeeIn, actor: User = Depends(require("write:employee")), db: Session = Depends(get_db)) -> EmployeeOut:
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if not body.code.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "An employee needs a code.")
    if _code_taken(db, body.code, employee_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "An employee with that code already exists.")
    _check_department(db, body.department_id)
    _check_identity(db, employee, body)
    scope.require_group(actor, body.employee_group)  # not moved into an entity the login does not have
    before = audit.employee_snapshot(employee)
    template_before = employee.role_name
    old_username = employee.username
    if body.role_name != template_before:
        _check_template_hand_out(db, actor, body.role_name)
    changes = body.model_dump(exclude={"profile", "login_password"})
    for key, value in changes.items():
        setattr(employee, key, value)
    employee.modified_by = actor.full_name
    with db.no_autoflush:  # the checks must see the login as it is, before the save's own flush moves it
        _sync_login(db, actor, employee, old_username, body.login_password)
    if body.profile is not None:
        profile_before = dict(employee.profile or {})
        employee.profile = {**(employee.profile or {}), **body.profile}  # keeps keys the form did not send
        _sync_salary(db, employee, actor)
        _sync_bank(db, employee, profile_before, actor)
    db.flush()
    db.refresh(employee)
    diff = audit.employee_changes(before, audit.employee_snapshot(employee))
    letters.after_employee_change(db, employee, diff, actor.full_name)
    leave_quota.after_employee_change(db, employee, diff)  # the leave entitlement is allotted at confirmation
    if access.allows(actor, "write:access") and employee.role_name != template_before:
        # Only a super administrator hands out a Role Template that carries access (SystemAdmin, HR, Accounts): the login follows it.
        for email in access.sync_login_role(db, employee):
            audit.record(db, actor, "update", "user", email, {"role": access.role_from_permissions(access.effective_for_employee(db, employee)), "because": f"role template {employee.role_name}"})
    audit.record(db, actor, "update", "employee", employee.id, {"changes": diff} if diff else None)
    db.commit()
    db.refresh(employee)
    return _employee_out(employee, actor)


@router.patch("/employees/{employee_id}/flags", response_model=EmployeeOut)
def set_employee_flags(employee_id: int, body: EmployeeFlags, actor: User = Depends(require("write:employee")), db: Session = Depends(get_db)) -> EmployeeOut:
    """Active/InActive and Whitelist/Blacklist, as in the Employee List action menu."""
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    before, watch_before = audit.employee_snapshot(employee), (employee.profile or {}).get("_watch") or "Whitelist"
    if body.account_status:
        employee.account_status = body.account_status
    if body.watch:
        employee.profile = {**(employee.profile or {}), "_watch": body.watch}
    diff = audit.employee_changes(before, audit.employee_snapshot(employee))
    if body.watch and body.watch != watch_before:
        diff.append({"type": f"{body.watch}ed Employee", "from": watch_before, "to": body.watch})
    audit.record(db, actor, "update", "employee", employee.id, {**body.model_dump(exclude_none=True), "changes": diff})
    db.commit()
    db.refresh(employee)
    return _employee_out(employee, actor)


SETUP_LINK_HOURS = 72


def _setup_links(db: Session, employee_ids: list[int]) -> list[PasswordLink]:
    """One password-setup token per employee, creating the login (role `employee`, inactive until the password is set) when it does not exist yet."""
    links: list[PasswordLink] = []
    for employee in db.scalars(select(Employee).where(Employee.id.in_(employee_ids))):
        email = employee.username.strip().lower()
        if not email or "@" not in email:
            continue
        user = db.scalar(select(User).where(User.employee_id == employee.id))
        if user and user.role != "employee":
            continue  # a link sets the password, so it must never reach an HR, developer or admin login
        if not user:
            if db.scalar(select(User).where(User.email == email)):
                continue  # that address belongs to another account
            user = access.ensure_default_login(db, employee)  # User role: active at once with the default password
            if user is None:
                user = User(email=email, full_name=employee.name, role="employee", employee_id=employee.id,
                            password_hash=hash_password(secrets.token_urlsafe(32)), is_active=False)
                db.add(user)
                db.flush()
        links.append(PasswordLink(
            employee_id=employee.id, code=employee.code, name=employee.name, email=user.email, expires_in_hours=SETUP_LINK_HOURS,
            token=create_setup_token(user, SETUP_LINK_HOURS),
        ))
    return links


@router.post("/employees/password-links", response_model=list[PasswordLink])
def create_password_links(body: PasswordLinkRequest, actor: User = Depends(require("write:employee")), db: Session = Depends(get_db)) -> list[PasswordLink]:
    """Password-setup links to hand out (the file the Send Credentials dialog downloads). Nothing is emailed here."""
    links = _setup_links(db, body.employee_ids)
    audit.record(db, actor, "password_link", "employee", "", {"count": len(links)})
    db.commit()
    return links


class EmailLinksRequest(PasswordLinkRequest):
    origin: str = Field(default="", max_length=200)  # the address of this application, so the link in the email opens it


@router.post("/employees/password-links/email")
def email_password_links(body: EmailLinksRequest, actor: User = Depends(require("write:employee")), db: Session = Depends(get_db)) -> dict[str, int | bool]:
    """Send Credentials by email: each employee gets their one-time password-setup link at their official email. Needs SMTP to be set up."""
    if not mailer.enabled(db):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Email is not set up yet. Set it up under Organization > Organization Settings > Email Settings, or download the links instead and hand them out.")
    asked = body.origin.strip().rstrip("/")
    # The link carries a one-time password-setup token: it may point only at this application (an address the server is configured for), never at an address the caller names.
    origin = asked if asked in get_settings().cors_list else mailer.config(db).app_url.rstrip("/")
    links = _setup_links(db, body.employee_ids)
    for link in links:
        mailer.queue(db, link.email, f"Your {get_settings().app_name} login",
                     f"Dear {link.name},\n\nYour login has been created. Set your password here (the link works once and expires in {link.expires_in_hours} hours):\n"
                     f"{origin}/setup-password?token={link.token}\n\nYour user name is {link.email}.\n")
    audit.record(db, actor, "password_link_email", "employee", "", {"count": len(links)})
    db.commit()
    return {"sent": len(links), "skipped": len(body.employee_ids) - len(links), "email_enabled": True}


@router.delete("/employees/{employee_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_employee(employee_id: int, actor: User = Depends(require("delete:employee")), db: Session = Depends(get_db)) -> None:
    """Delete in the Employee List action menu: the employee is hidden from every screen and report and their login is switched off; the rows stay
    (services/employee_delete.py). For a login with `delete:employee` and All Entities. InActive (the flags endpoint) is the way to keep somebody in the lists."""
    if not employee_delete.may_delete(actor):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a login with all entities can delete an employee.")
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if actor.employee_id == employee.id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You cannot delete your own employee record.")
    from app.api.v1.endpoints.auth import _developer_only, _may_manage  # imported late, as in _sync_login

    for user in employee_delete.logins_of(db, employee):  # the delete switches the login off: never one with more access than the login deleting
        _developer_only(actor, target=user)
        _may_manage(actor, access.permissions_of(db, user))
    code, name = employee.code, employee.name
    kept = employee_delete.remove(db, employee, actor.full_name)
    audit.record(db, actor, "delete", "employee", employee.id, {"code": code, "name": name, "logins": [login["email"] for login in kept["logins"]],
                                                                 "changes": [{"type": "Employee Deleted", "from": code, "to": "--"}]})
    db.commit()


# ---- announcements --------------------------------------------------------------------------------------------------


@router.get("/announcements", response_model=list[AnnouncementOut])
def list_announcements(kind: str | None = None, _: User = Depends(require("read:announcement")), db: Session = Depends(get_db)) -> list[Announcement]:
    stmt = select(Announcement).order_by(Announcement.id.desc())
    if kind:
        stmt = stmt.where(Announcement.kind == kind)
    return list(db.scalars(stmt))


@router.post("/announcements", response_model=AnnouncementOut, status_code=status.HTTP_201_CREATED)
def create_announcement(body: AnnouncementIn, actor: User = Depends(require("write:announcement")), db: Session = Depends(get_db)) -> Announcement:
    if body.end_date < body.start_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "end_date cannot be before start_date.")
    row = Announcement(**body.model_dump(), added_by=actor.full_name)
    db.add(row)
    db.flush()
    audit.record(db, actor, "create", "announcement", row.id, {"title": row.title})
    notifications.announced(db, row.title, actor)
    db.commit()
    return row


@router.put("/announcements/{announcement_id}", response_model=AnnouncementOut)
def update_announcement(announcement_id: int, body: AnnouncementIn, actor: User = Depends(require("write:announcement")), db: Session = Depends(get_db)) -> Announcement:
    row = db.get(Announcement, announcement_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Announcement not found.")
    if body.end_date < body.start_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "end_date cannot be before start_date.")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    audit.record(db, actor, "update", "announcement", row.id)
    db.commit()
    return row


@router.delete("/announcements/{announcement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_announcement(announcement_id: int, actor: User = Depends(require("delete:announcement")), db: Session = Depends(get_db)) -> None:
    row = db.get(Announcement, announcement_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Announcement not found.")
    audit.record(db, actor, "delete", "announcement", row.id, {"title": row.title})
    db.delete(row)
    db.commit()


# ---- polls ----------------------------------------------------------------------------------------------------------


def _poll_open(poll: Poll) -> bool:
    ends = leave_service.parse_day(poll.ends_on)
    return poll.status == "Open" and (ends is None or ends >= date.today())


def _poll_out(db: Session, poll: Poll, viewer: User) -> PollOut:
    out = PollOut.model_validate(poll)
    out.votes = {option: 0 for option in poll.options or []}
    for vote in db.scalars(select(PollVote).where(PollVote.poll_id == poll.id)):
        out.votes[vote.option] = out.votes.get(vote.option, 0) + 1
        if vote.user_id == viewer.id:
            out.my_vote = vote.option
    out.can_vote = bool(poll.options) and _poll_open(poll) and _poll_for(db, poll, viewer)
    return out


def _poll_for(db: Session, poll: Poll, viewer: User) -> bool:
    """HR sees (and may vote in) every poll; anyone else only a poll whose audience includes their employee record."""
    if access.allows(viewer, "write:poll"):
        return True
    employee = db.get(Employee, viewer.employee_id) if viewer.employee_id else None
    return employee is not None and polls_service.audience_includes(poll.audience, employee)


@router.get("/polls", response_model=list[PollOut])
def list_polls(status_filter: str | None = Query(None, alias="status"), q: str = "", viewer: User = Depends(require("read:poll")), db: Session = Depends(get_db)) -> list[PollOut]:
    stmt = select(Poll).order_by(Poll.id.desc())
    if status_filter:
        stmt = stmt.where(Poll.status == status_filter)
    if q.strip():
        stmt = stmt.where(Poll.title.ilike(f"%{q.strip()}%"))
    return [_poll_out(db, poll, viewer) for poll in db.scalars(stmt) if _poll_for(db, poll, viewer)]


def _poll_fields(body: PollIn) -> dict:
    data = body.model_dump()
    data["audience"] = polls_service.clean_audience(data.get("audience"))
    return data


@router.put("/polls/{poll_id}", response_model=PollOut)
def update_poll(poll_id: int, body: PollIn, actor: User = Depends(require("write:poll")), db: Session = Depends(get_db)) -> PollOut:
    poll = db.get(Poll, poll_id)
    if not poll:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Poll not found.")
    for key, value in _poll_fields(body).items():
        setattr(poll, key, value)
    for vote in db.scalars(select(PollVote).where(PollVote.poll_id == poll_id)):
        if vote.option not in (poll.options or []):
            db.delete(vote)  # the option was removed: its votes go with it
    audit.record(db, actor, "update", "poll", poll_id, {"title": poll.title})
    db.commit()
    return _poll_out(db, poll, actor)


@router.delete("/polls/{poll_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_poll(poll_id: int, actor: User = Depends(require("delete:poll")), db: Session = Depends(get_db)) -> None:
    poll = db.get(Poll, poll_id)
    if not poll:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Poll not found.")
    db.execute(delete(PollVote).where(PollVote.poll_id == poll_id))
    db.delete(poll)
    audit.record(db, actor, "delete", "poll", poll_id)
    db.commit()


@router.post("/polls/{poll_id}/vote", response_model=PollOut)
def vote_in_poll(poll_id: int, body: PollVoteIn, viewer: User = Depends(require("read:poll")), db: Session = Depends(get_db)) -> PollOut:
    """Vote for one option of an open poll; voting again changes the vote."""
    poll = db.get(Poll, poll_id)
    if not poll:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Poll not found.")
    if not _poll_open(poll):
        raise HTTPException(status.HTTP_409_CONFLICT, "This poll is closed.")
    if not _poll_for(db, poll, viewer):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This poll is not for you.")
    if body.option not in (poll.options or []):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose one of the poll's options.")
    vote = db.scalar(select(PollVote).where(PollVote.poll_id == poll_id, PollVote.user_id == viewer.id))
    if vote is None:
        db.add(PollVote(poll_id=poll_id, user_id=viewer.id, option=body.option))
    else:
        vote.option = body.option
    db.commit()
    return _poll_out(db, poll, viewer)


@router.post("/polls", response_model=PollOut, status_code=status.HTTP_201_CREATED)
def create_poll(body: PollIn, actor: User = Depends(require("write:poll")), db: Session = Depends(get_db)) -> PollOut:
    row = Poll(**_poll_fields(body), added_by=actor.full_name)
    db.add(row)
    db.flush()
    if row.status == "Open" and row.options:
        polls_service.announce(db, row)  # a bell message (and an email copy when the poll asks for it) for the people it is for
    audit.record(db, actor, "create", "poll", row.id, {"title": row.title})
    db.commit()
    return _poll_out(db, row, actor)


@router.patch("/polls/{poll_id}/status", response_model=PollOut)
def set_poll_status(poll_id: int, body: PollStatus, actor: User = Depends(require("write:poll")), db: Session = Depends(get_db)) -> Poll:
    row = db.get(Poll, poll_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Poll not found.")
    row.status = body.status
    audit.record(db, actor, "update", "poll", row.id, {"status": body.status})
    db.commit()
    return row

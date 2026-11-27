"""Letters: write one from a template, review it, issue it; employees read the letters issued to them."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, require
from app.db.session import get_db
from app.models import Employee, Letter, User
from app.schemas.common import Page
from app.services import access, audit, letters as service

router = APIRouter(prefix="/letters", tags=["letters"])
WRITE = "write:letter"


class KindOut(BaseModel):
    kind: str
    category: str
    requestable: bool
    fields: list[str]


class LetterIn(BaseModel):
    employee_id: int
    kind: str = Field(min_length=2, max_length=80)
    fields: dict[str, str] = Field(default_factory=dict)
    issue: bool = False
    note: str = Field(default="", max_length=500)


class Preview(BaseModel):
    subject: str
    body: str
    missing: list[str]


class LetterOut(BaseModel):
    id: int
    ref_no: str
    employee_id: int
    employee_name: str
    employee_code: str
    kind: str
    subject: str
    body: str
    fields: dict[str, Any] | None
    status: str
    source: str
    created_by: str
    issued_by: str
    issued_at: datetime | None
    note: str
    created_at: datetime


class LetterEdit(BaseModel):
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20000)


def _out(letter: Letter, employee: Employee | None) -> LetterOut:
    return LetterOut(
        id=letter.id, ref_no=letter.ref_no, employee_id=letter.employee_id, employee_name=employee.name if employee else "", employee_code=employee.code if employee else "", kind=letter.kind,
        subject=letter.subject, body=letter.body, fields=letter.fields, status=letter.status, source=letter.source, created_by=letter.created_by, issued_by=letter.issued_by,
        issued_at=letter.issued_at, note=letter.note, created_at=letter.created_at,
    )


def _employee(db: Session, employee_id: int) -> Employee:
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    return employee


def _template(db: Session, kind: str) -> service.Template:
    template = service.template_named(db, kind)
    if not template:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"There is no active letter template named {kind}.")
    return template


@router.get("/kinds", response_model=list[KindOut])
def kinds(_: User = Depends(current_user), db: Session = Depends(get_db)) -> list[KindOut]:
    """The letters that can be written and the extra inputs each asks for (employees see the ones they may request)."""
    items = service.templates(db)
    db.commit()  # a first call may have seeded the defaults
    return [KindOut(kind=item.name, category=item.category, requestable=item.requestable, fields=item.fields) for item in items]


@router.post("/preview", response_model=Preview)
def preview(body: LetterIn, _: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> Preview:
    employee, template = _employee(db, body.employee_id), _template(db, body.kind)
    ctx = service.context(db, employee, body.fields)
    subject, _missing = service.render(template.subject, ctx)
    text, missing = service.render(template.body, ctx)
    return Preview(subject=subject, body=text, missing=missing)


@router.post("", response_model=LetterOut, status_code=status.HTTP_201_CREATED)
def create_letter(body: LetterIn, actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> LetterOut:
    employee, template = _employee(db, body.employee_id), _template(db, body.kind)
    letter = service.create(db, employee, template, body.fields, actor.full_name, status="Issued" if body.issue else "Draft", note=body.note)
    if body.issue:
        service.tell_employee(db, letter)
    audit.record(db, actor, "issue" if body.issue else "draft", "letter", letter.id, {"kind": letter.kind, "employee": employee.code})
    db.commit()
    return _out(letter, employee)


@router.get("", response_model=Page[LetterOut])
def list_letters(
    code: str = "", name: str = "", kind: str = "", state: str = "", from_date: str = "", to_date: str = "", page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=200),
    actor: User = Depends(current_user), db: Session = Depends(get_db),
) -> Page[LetterOut]:
    """HR sees every letter; anybody else only the letters issued to them."""
    from app.services.leave import parse_day

    hr = access.allows(actor, WRITE)
    stmt = select(Letter, Employee).join(Employee, Employee.id == Letter.employee_id).order_by(Letter.id.desc())
    if not hr:
        if not actor.employee_id:
            return Page(items=[], total=0, page=page, size=size)
        stmt = stmt.where(Letter.employee_id == actor.employee_id, Letter.status == "Issued")
    else:
        if code.strip():
            stmt = stmt.where(Employee.code.contains(code.strip()))
        if name.strip():
            stmt = stmt.where(Employee.name.contains(name.strip()))
        if state and state not in ("--ALL--", "ALL"):
            stmt = stmt.where(Letter.status == state)
    if kind and kind not in ("--ALL--", "ALL"):
        stmt = stmt.where(Letter.kind == kind)
    start, end = parse_day(from_date), parse_day(to_date)
    if start:
        stmt = stmt.where(Letter.created_at >= datetime.combine(start, datetime.min.time()))
    if end:
        stmt = stmt.where(Letter.created_at <= datetime.combine(end, datetime.max.time()))
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0  # the database counts and pages: a call loads one page, not every letter
    chunk = db.execute(stmt.offset((page - 1) * size).limit(size)).all()
    return Page(items=[_out(letter, employee) for letter, employee in chunk], total=total, page=page, size=size)


def _load(db: Session, letter_id: int, actor: User, hr_only: bool = False) -> tuple[Letter, Employee]:
    letter = db.get(Letter, letter_id)
    hr = access.allows(actor, WRITE)
    own = letter is not None and actor.employee_id == letter.employee_id and letter.status == "Issued"
    if not letter or not (hr or (own and not hr_only)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Letter not found.")
    return letter, db.get(Employee, letter.employee_id)  # type: ignore[return-value]


@router.get("/{letter_id}", response_model=LetterOut)
def get_letter(letter_id: int, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> LetterOut:
    letter, employee = _load(db, letter_id, actor)
    return _out(letter, employee)


@router.put("/{letter_id}", response_model=LetterOut)
def edit_letter(letter_id: int, body: LetterEdit, actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> LetterOut:
    letter, employee = _load(db, letter_id, actor, hr_only=True)
    if letter.status != "Draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a draft can be edited. Cancel this letter and write a new one.")
    letter.subject, letter.body = body.subject.strip(), body.body
    audit.record(db, actor, "update", "letter", letter.id)
    db.commit()
    return _out(letter, employee)


@router.post("/{letter_id}/issue", response_model=LetterOut)
def issue_letter(letter_id: int, actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> LetterOut:
    letter, employee = _load(db, letter_id, actor, hr_only=True)
    if letter.status != "Draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"This letter is already {letter.status.lower()}.")
    letter.status, letter.issued_by, letter.issued_at = "Issued", actor.full_name, datetime.now()
    service.tell_employee(db, letter)
    audit.record(db, actor, "issue", "letter", letter.id)
    db.commit()
    return _out(letter, employee)


@router.post("/{letter_id}/cancel", response_model=LetterOut)
def cancel_letter(letter_id: int, actor: User = Depends(require(WRITE)), db: Session = Depends(get_db)) -> LetterOut:
    letter, employee = _load(db, letter_id, actor, hr_only=True)
    if letter.status == "Cancelled":
        raise HTTPException(status.HTTP_409_CONFLICT, "This letter is already cancelled.")
    letter.status = "Cancelled"
    audit.record(db, actor, "cancel", "letter", letter.id)
    db.commit()
    return _out(letter, employee)

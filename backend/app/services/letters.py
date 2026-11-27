"""Letters: templates (editable text with placeholders), filling them from an employee, and issuing them.

Templates live in the generic record store under ``catalog-letter-template`` so HR edits them like any other list. A row is
``[name, subject, body, extra inputs, category, can employees request it (Yes/No)]``; an empty catalog is seeded from
``letter_defaults``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Employee, EmployeeSalary, Letter, ListRecord, SettingValue
from app.services import letter_defaults, notifications

TEMPLATE_SCREEN = "catalog-letter-template"
SETTINGS = "letters"


@dataclass
class Template:
    id: int
    name: str
    subject: str
    body: str
    fields: list[str]
    category: str
    requestable: bool


def ensure_templates(db: Session) -> None:
    """Seed the company's letters into an empty catalog (so a new installation has them without a setup step)."""
    if db.scalar(select(func.count()).select_from(ListRecord).where(ListRecord.screen == TEMPLATE_SCREEN)):
        return
    for item in letter_defaults.DEFAULTS:
        db.add(ListRecord(screen=TEMPLATE_SCREEN, cells=[item["name"], item["subject"], item["body"], item["fields"], item["category"], "Yes" if item["requestable"] else "No"], status="Active", created_by="System"))
    db.flush()


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def templates(db: Session, only_active: bool = True) -> list[Template]:
    ensure_templates(db)
    found = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == TEMPLATE_SCREEN, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        cells = row.cells if isinstance(row.cells, list) else []
        if len(cells) < 3 or not str(cells[0]).strip() or (only_active and row.status == "Inactive"):
            continue
        found.append(Template(row.id, str(cells[0]).strip(), str(cells[1] or ""), str(cells[2] or ""), _as_list(cells[3] if len(cells) > 3 else []),
                              str(cells[4]) if len(cells) > 4 else "", len(cells) > 5 and str(cells[5]).strip().lower() == "yes"))
    return found


def template_named(db: Session, name: str) -> Template | None:
    return next((item for item in templates(db) if item.name.lower() == name.strip().lower()), None)


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def setting(db: Session, field: str, default: str = "") -> str:
    row = db.scalar(select(SettingValue).where(SettingValue.screen == SETTINGS, SettingValue.field == field))
    return (row.value if row and row.value else default).strip()


def _day(value: str | None) -> str:
    from app.services.leave import parse_day

    parsed = parse_day(value)
    return parsed.strftime("%d %B %Y") if parsed else (value or "")


def context(db: Session, employee: Employee, fields: dict[str, str], ref_no: str = "") -> dict[str, str]:
    """Every placeholder the letter can use, for this employee and these extra inputs (dates shown as 22 October 2026)."""
    salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee.id))
    profile = employee.profile or {}
    base = {
        "company": employee.employee_group or setting(db, "company", "The Company"), "today": date.today().strftime("%d %B %Y"), "ref_no": ref_no or "(assigned when saved)",
        "name": employee.name, "father_name": str(profile.get("FatherName") or ""), "code": employee.code, "cnic": employee.cnic, "designation": employee.designation,
        "department": employee.department.name if employee.department else "", "station": employee.station, "joining_date": _day(employee.joining_date),
        "manager": employee.reports_to.split(" (")[0] if employee.reports_to else "", "signatory": setting(db, "signatory", "Head of HR"),
        "gross_salary": f"{salary.monthly_gross:,.0f}" if salary is not None else "", "last_working_day": _day(str(profile.get("LeavingDate") or "")),
    }
    for label, value in fields.items():
        text = str(value or "").strip()
        base[slug(label)] = _day(text) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else text
    return base


def render(text: str, values: dict[str, str]) -> tuple[str, list[str]]:
    """``text`` with every {{placeholder}} filled in, and the placeholders that had nothing to fill them."""
    missing: list[str] = []

    def fill(match: re.Match[str]) -> str:
        key = match.group(1).strip().lower()
        value = values.get(key, "")
        if not value and key not in missing:
            missing.append(key)
        return value

    return re.sub(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", fill, text), missing


def next_ref(db: Session) -> str:
    year = date.today().year
    count = db.scalar(select(func.count()).select_from(Letter).where(Letter.ref_no.like(f"LTR-{year}-%"))) or 0
    return f"LTR-{year}-{count + 1:04d}"


def create(db: Session, employee: Employee, template: Template, fields: dict[str, str], by: str, source: str = "hr", status: str = "Draft", request_id: int | None = None, note: str = "") -> Letter:
    ref = next_ref(db)
    ctx = context(db, employee, fields, ref)
    subject, _ = render(template.subject, ctx)
    body, _ = render(template.body, ctx)
    letter = Letter(
        ref_no=ref, employee_id=employee.id, kind=template.name, subject=subject, body=body, fields=fields, status=status, source=source, request_id=request_id,
        created_by=by, note=note, issued_by=by if status == "Issued" else "", issued_at=datetime.now() if status == "Issued" else None,
    )
    db.add(letter)
    db.flush()
    return letter


def tell_employee(db: Session, letter: Letter) -> None:
    notifications.push(db, notifications.users_of_employees(db, [letter.employee_id]), f"Your {letter.kind} is ready", f"Reference {letter.ref_no}. Find it under Letters > My Letters.", kind="letter")


def on_request_approved(db: Session, screen: str, data: dict[str, Any], by: str, request_id: int | None = None) -> None:
    """A letter request approved by HR becomes an issued letter the employee finds under My Letters."""
    if screen != "letter-request":
        return
    values = data.get("values") or {}
    employee = db.get(Employee, int(data["employeeId"])) if str(data.get("employeeId") or "").isdigit() else None
    template = template_named(db, str(values.get("LetterType") or ""))
    if employee is None or template is None:
        return
    fields = {label: str(values.get(slug(label)) or values.get(label.replace(" ", "")) or "") for label in template.fields}
    fields.update({"Addressed To": str(values.get("AddressedTo") or ""), "Purpose": str(values.get("Purpose") or values.get("Reason") or "")})
    wanted = {label: fields.get(label, "") for label in template.fields}
    letter = create(db, employee, template, wanted, by, source="request", status="Issued", request_id=request_id)
    tell_employee(db, letter)


def after_employee_change(db: Session, employee: Employee, changes: list[dict[str, Any]], by: str) -> None:
    """Probation ended (status moved from Probation to confirmed): draft the confirmation letter for HR to review and issue."""
    moved = next((item for item in changes if item.get("type") == "Change in Employee Status" and str(item.get("from") or "").lower() in ("probation", "probationary")
                  and str(item.get("to") or "").lower() not in ("probation", "probationary", "notice period", "")), None)
    if not moved:
        return
    template = template_named(db, "Confirmation Letter")
    if template is None or db.scalar(select(Letter.id).where(Letter.employee_id == employee.id, Letter.kind == template.name, Letter.status != "Cancelled")):
        return
    letter = create(db, employee, template, {"Confirmation Date": date.today().isoformat()}, "System", source="auto", note="Created automatically when probation ended.")
    notifications.push(db, notifications.hr_users(db, employee.id), f"Confirmation letter ready for {employee.name}", f"Review and issue {letter.ref_no} under Letters > Letters Register.", kind="letter")

"""Employee data accuracy: what is missing, malformed, duplicated or inconsistent in the employee records.

Every rule lists the employees that break it. Only active employees are checked (the former ones are history).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta, datetime
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.services import rehire
from app.models import Employee
from app.services.leave import parse_day

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PROBATION_DAYS = 90  # the company's probation period; an employee's ExpectedConfirmationDays overrides it


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    group: str  # Missing | Invalid | Duplicate | Consistency
    severity: str  # high | medium | low


RULES = [
    Rule("missing-cnic", "CNIC missing", "Missing", "high"),
    Rule("invalid-cnic", "CNIC is not 13 digits", "Invalid", "high"),
    Rule("duplicate-cnic", "Same CNIC on more than one employee", "Duplicate", "high"),
    Rule("missing-mobile", "Mobile number missing", "Missing", "medium"),
    Rule("invalid-mobile", "Mobile number looks wrong", "Invalid", "medium"),
    Rule("missing-birthday", "Date of birth missing", "Missing", "medium"),
    Rule("age-implausible", "Date of birth gives an age under 16 or over 75", "Invalid", "medium"),
    Rule("under-18", "Under 18 years old", "Invalid", "high"),
    Rule("missing-gender", "Gender missing", "Missing", "low"),
    Rule("missing-bank", "Bank account missing (needed for payroll)", "Missing", "high"),
    Rule("missing-emergency", "Emergency contact missing", "Missing", "low"),
    Rule("missing-email", "Company email missing", "Missing", "medium"),
    Rule("invalid-email", "Email address is not valid", "Invalid", "medium"),
    Rule("duplicate-email", "Same email on more than one employee", "Duplicate", "high"),
    Rule("duplicate-punch", "Same punch code on more than one employee", "Duplicate", "high"),
    Rule("missing-designation", "Designation missing", "Missing", "medium"),
    Rule("missing-department", "Department missing", "Missing", "medium"),
    Rule("missing-joining", "Joining date missing", "Missing", "high"),
    Rule("joining-future", "Joining date is in the future", "Consistency", "medium"),
    Rule("missing-manager", "Reports-to missing", "Missing", "medium"),
    Rule("unknown-manager", "Reports-to is not an employee in the system", "Consistency", "medium"),
    Rule("probation-overdue", "Probation is over but the employee is still on probation", "Consistency", "medium"),
]
BY_ID = {rule.id: rule for rule in RULES}


def digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def valid_cnic(value: str | None) -> bool:
    return len(digits(value)) == 13


def valid_mobile(value: str | None) -> bool:
    return 10 <= len(digits(value)) <= 15 and re.fullmatch(r"[\d+\s()./-]+", (value or "").strip()) is not None


def valid_code(value: str | None) -> bool:
    """Employee and punch codes are numbers, possibly in groups: 21-10-1420, 300101. No letters."""
    return re.fullmatch(r"\d[\d-]*", (value or "").strip()) is not None


def valid_person_name(value: str | None) -> bool:
    """A person's name has letters (with spaces, dots, apostrophes and hyphens), never digits."""
    text = (value or "").strip()
    return bool(text) and re.fullmatch(r"[^\W\d_][^\d_]*", text) is not None


def dashed_cnic(value: str | None) -> str:
    """A 13-digit CNIC written the official way: 00000-0000000-0; anything else is returned as typed."""
    found = digits(value)
    return f"{found[:5]}-{found[5:12]}-{found[12]}" if len(found) == 13 else (value or "").strip()


DATE_FORMATS = ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%d/%b/%Y", "%d/%B/%Y", "%d/%m/%Y")


def birth_date(value: str | None) -> date | None:
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime((value or "").strip(), fmt).date()
        except ValueError:
            continue
    return None


def age_on(born: date, today: date) -> int:
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _profile(e: Employee, key: str) -> str:
    value = (e.profile or {}).get(key, "")
    return value.strip() if isinstance(value, str) else ""


def _manager_code(label: str) -> str:
    found = re.search(r"\(([^()]+)\)\s*$", label or "")
    return found.group(1).strip() if found else ""


def check(db: Session, today: date | None = None) -> dict[str, list[tuple[Employee, str]]]:
    """rule id -> [(employee, what is wrong)] for the active employees."""
    today = today or date.today()
    everyone = list(db.scalars(select(Employee)))
    people = [e for e in everyone if e.account_status == "Active"]
    codes = {e.code for e in everyone}
    names = {e.name.strip().lower() for e in everyone}
    found: dict[str, list[tuple[Employee, str]]] = {rule.id: [] for rule in RULES}

    def add(rule: str, e: Employee, detail: str = "") -> None:
        found[rule].append((e, detail))

    cnic_owners: dict[str, list[Employee]] = defaultdict(list)
    email_owners: dict[str, list[Employee]] = defaultdict(list)
    punch_owners: dict[str, list[Employee]] = defaultdict(list)
    for e in people:
        if not (e.cnic or "").strip():
            add("missing-cnic", e)
        elif not valid_cnic(e.cnic):
            add("invalid-cnic", e, f"CNIC {e.cnic}")
        else:
            cnic_owners[digits(e.cnic)].append(e)
        mobile = _profile(e, "MobileNo")
        if not mobile:
            add("missing-mobile", e)
        elif not valid_mobile(mobile):
            add("invalid-mobile", e, mobile)
        born = parse_day(e.birthday)
        if not born:
            add("missing-birthday", e)
        else:
            age = (today - born).days // 365
            if age < 16 or age > 75:
                add("age-implausible", e, f"born {born.isoformat()} (age {age})")
            if age < 18:
                add("under-18", e, f"born {born.isoformat()} (age {age})")
        if not _profile(e, "Gender"):
            add("missing-gender", e)
        if not _profile(e, "AccountNo"):
            add("missing-bank", e)
        if not _profile(e, "EmergencyContactPerson"):
            add("missing-emergency", e)
        email = (e.username or "").strip().lower()
        if not email:
            add("missing-email", e)
        elif not EMAIL.match(email):
            add("invalid-email", e, email)
        else:
            email_owners[email].append(e)
        if (e.punch or "").strip():
            punch_owners[e.punch.strip()].append(e)
        if not (e.designation or "").strip():
            add("missing-designation", e)
        if not e.department_id:
            add("missing-department", e)
        joined = parse_day(e.joining_date)
        if not joined:
            add("missing-joining", e)
        elif joined > today:
            add("joining-future", e, f"joins {joined.isoformat()}")
        manager = (e.reports_to or "").strip()
        if not manager:
            add("missing-manager", e)
        elif (_manager_code(manager) or manager) not in codes and manager.split(" (")[0].strip().lower() not in names:
            add("unknown-manager", e, manager)
        if joined and (e.employment_status or "").strip().lower() in ("probation", "probationary"):
            try:
                allowed = int(float(_profile(e, "ExpectedConfirmationDays") or PROBATION_DAYS))
            except ValueError:
                allowed = PROBATION_DAYS
            if joined + timedelta(days=allowed) < today:
                add("probation-overdue", e, f"joined {joined.isoformat()}, due {(joined + timedelta(days=allowed)).isoformat()}")

    for owners, rule, label in ((cnic_owners, "duplicate-cnic", "CNIC"), (email_owners, "duplicate-email", "email"), (punch_owners, "duplicate-punch", "punch code")):
        for value, group in owners.items():
            if len(group) > 1:
                for e in group:
                    others = [other for other in group if other.id != e.id and not rehire.linked(e, other)]  # a rehired person shares details with their old record
                    if others:
                        add(rule, e, f"{label} {value} is shared with " + ", ".join(other.code for other in others))
    return found


def summary(db: Session, today: date | None = None) -> dict:
    found = check(db, today)
    active = db.scalar(select(func.count()).select_from(Employee).where(Employee.account_status == "Active")) or 0
    flagged = {e.id for items in found.values() for e, _ in items}
    return {
        "active_employees": active, "employees_with_issues": len(flagged),
        "score": round(100 * (active - len(flagged)) / active, 1) if active else 100.0,
        "rules": [{"id": rule.id, "title": rule.title, "group": rule.group, "severity": rule.severity, "count": len(found[rule.id])} for rule in RULES],
    }


Check = Callable[[Employee], str]


def identity_problem(db: Session, employee: Employee | None, cnic: str | None, mobile: str | None = None) -> str:
    """A message when a CNIC (or mobile number) being saved is malformed or already belongs to somebody else; '' when it is fine.

    Only a value that is being changed is judged, so an old record with a bad number can still be edited."""
    if cnic is not None and cnic.strip() and (employee is None or (employee.cnic or "") != cnic):
        if not valid_cnic(cnic):
            return "CNIC must have 13 digits (for example 42101-1234567-1)."
        table = Employee.__table__.c  # Core select: a login limited to some entities must still find a CNIC held in another entity
        wanted = digits(cnic)
        for row in db.execute(select(table.id).where(table.cnic != "", table.is_deleted.is_(False), table.id != (employee.id if employee is not None else 0)).add_columns(table.cnic)):
            if digits(row.cnic) != wanted:
                continue
            other = db.get(Employee, row.id)  # None when the login's entities do not cover that employee
            if other is None:
                return "That CNIC already belongs to an employee of another entity."
            if employee is None or not rehire.linked(other, employee):
                return f"That CNIC already belongs to {other.name} ({other.code})."
    if mobile is not None and mobile.strip() and not valid_mobile(mobile):
        return "The mobile number is not valid."
    return ""

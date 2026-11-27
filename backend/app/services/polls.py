"""Polls: who a poll is for, and telling them it exists.

A poll's audience is a set of optional filters (employee status, gender, country, province, city, area, station, department, employee
group, designation); an empty filter means everybody, and the exempted employees are left out. Employees only see the polls that
are for them; HR sees every poll.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, Poll
from app.services import notifications, reports as report_service

LIST_FILTERS = {
    "employee_status": lambda e: e.employment_status, "country": lambda e: e.country, "province": lambda e: e.province, "city": lambda e: e.city, "area": lambda e: e.area,
    "station": lambda e: e.station, "department": report_service.dept, "employee_group": lambda e: e.employee_group, "designation": lambda e: e.designation,
}


def clean_audience(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    audience: dict[str, Any] = {key: [str(v) for v in (raw.get(key) or []) if str(v).strip()] for key in LIST_FILTERS}
    gender = str(raw.get("gender") or "ALL")
    audience["gender"] = gender if gender in ("Male", "Female") else "ALL"
    audience["exempted"] = [str(v) for v in (raw.get("exempted") or []) if str(v).strip()]  # employee codes
    audience["send_email"] = "Yes" if str(raw.get("send_email")) == "Yes" else "No"
    return audience


def audience_includes(audience: dict[str, Any] | None, employee: Employee) -> bool:
    audience = audience or {}
    if employee.code in (audience.get("exempted") or []):
        return False
    for key, getter in LIST_FILTERS.items():
        wanted = audience.get(key) or []
        if wanted and str(getter(employee) or "") not in wanted:
            return False
    gender = audience.get("gender") or "ALL"
    return gender == "ALL" or str((employee.profile or {}).get("Gender") or "") == gender


def audience_employees(db: Session, poll: Poll) -> list[Employee]:
    return [e for e in db.scalars(select(Employee).where(Employee.account_status == "Active")) if audience_includes(poll.audience, e)]


def announce(db: Session, poll: Poll) -> int:
    """A bell message for everybody the poll is for (an email copy too when the poll says so and mail is set up)."""
    people = audience_employees(db, poll)
    wanted = (poll.audience or {}).get("send_email") == "Yes"
    return notifications.push(db, notifications.users_of_employees(db, [e.id for e in people]), f"New poll: {poll.title}", poll.question[:200] or "Your opinion is wanted.", kind="poll", email=wanted)

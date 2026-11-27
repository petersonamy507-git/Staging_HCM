"""Employee codes, and bringing a former employee back.

A rehire never reuses the old record: the person gets a new employee code and a fresh record (new joining date, no leaving date),
while the old record stays as it was, with its attendance, payslips and leaving details, and the two are linked both ways
(``PreviousCode`` and ``_rehireOf`` on the new one, ``_rehiredAs`` on the old one). So the employment history is never lost.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, SettingValue, User
from app.services import separation_policy

SETTINGS = "EmployeeSetting"  # Employee > Employee Setting > General Employee Setting
# What belongs to the old employment and must not be copied onto the new record.
OWN_TO_OLD_JOB = {"_rehire", "_rehiredAs", "_rehireOf", "_watch", "LeavingDate", "ResignDate", "LeavingReason", "LastWorkingDate", "ConfirmationDate", "ContractStartDate", "ContractEndDate"}
# Details HR may change while rehiring (the rest is copied from the former record).
CHANGEABLE = ("employment_status", "designation", "sub_department", "employee_group", "station", "division", "grade", "reports_to", "department_id", "vendor", "joining_date")


def code_prefix(db: Session) -> str:
    row = db.scalar(select(SettingValue).where(SettingValue.screen == SETTINGS, SettingValue.field == "codePrefix"))
    return (row.value if row else "").strip()


def next_code(db: Session) -> str:
    """The next free employee code.

    With a prefix set (Employee Settings) it continues that series. Without one it continues the series of the newest employee: the same
    text before the number and the same number of digits ('21-80-8500' is followed by '21-80-8501'), so a stray code of another shape
    elsewhere in the list does not decide the next one."""
    prefix, width = code_prefix(db), 0
    table = Employee.__table__.c  # Core selects: a login limited to some entities is not narrowed by them, so it cannot be offered a code that another entity's employee already holds
    if not prefix:
        # the newest code that is a number decides the series (a stray code with letters, such as "TEST 2", must not)
        newest_code = next((code for code in db.scalars(select(table.code).order_by(table.id.desc()).limit(200)) if re.fullmatch(r"\d[\d-]*", code or "")), "")
        newest = re.match(r"^(.*?)(\d+)$", newest_code)
        prefix, width = (newest.group(1), len(newest.group(2))) if newest else ("", 0)
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    best, widest = 0, 0
    taken = set()
    for code in db.scalars(select(table.code)):
        taken.add(code)
        found = pattern.match(code)
        if found and (not width or len(found.group(1)) == width) and int(found.group(1)) >= best:
            best, widest = int(found.group(1)), len(found.group(1))
    number, pad = best + 1, widest
    while f"{prefix}{str(number).zfill(pad)}" in taken:
        number += 1
    return f"{prefix}{str(number).zfill(pad)}"


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def search(db: Session, query: str, limit: int = 30, sensitive: bool = True) -> list[dict[str, Any]]:
    """Former (inactive) employees matching a code, name, CNIC or phone number, each with the reason they cannot come back, if any. Without `sensitive` only code and name are searched and no CNIC or phone number is returned."""
    text = query.strip().lower()
    numbers = _digits(query)
    found = []
    for employee in db.scalars(select(Employee).where(Employee.account_status != "Active").order_by(Employee.name)):
        profile = employee.profile or {}
        mobile = _digits(profile.get("MobileNo"))
        hit = bool(text) and (text in employee.code.lower() or text in employee.name.lower()
                              or (sensitive and len(numbers) >= 4 and (numbers in _digits(employee.cnic) or (mobile and numbers in mobile))))
        if not hit and text:
            continue
        again = profile.get("_rehiredAs") or {}
        found.append({
            "id": employee.id, "code": employee.code, "name": employee.name, "cnic": employee.cnic if sensitive else "", "mobile": str(profile.get("MobileNo") or "") if sensitive else "",
            "designation": employee.designation, "left": str(profile.get("LeavingDate") or (profile.get("_rehire") or {}).get("left") or ""),
            "reason": str((profile.get("_rehire") or {}).get("reason") or profile.get("LeavingReason") or ""),
            "problem": f"already rehired as {again.get('code')}" if again else separation_policy.rehire_problem(profile),
        })
        if len(found) >= limit:
            break
    return found


def rehire(db: Session, former: Employee, changes: dict[str, Any], today: date | None = None) -> Employee:
    """A new employee record, with a new code, for a former employee. Raises ValueError when they cannot be rehired."""
    today = today or date.today()
    profile = former.profile or {}
    if former.account_status == "Active":
        raise ValueError(f"{former.name} ({former.code}) is still active.")
    if profile.get("_rehiredAs"):
        raise ValueError(f"{former.name} was already rehired as {profile['_rehiredAs'].get('code')}.")
    problem = separation_policy.rehire_problem(profile, today)
    if problem:
        raise ValueError(f"{former.name} ({former.code}) {problem}.")
    unknown = set(changes) - set(CHANGEABLE)
    if unknown:
        raise ValueError(f"These details cannot be changed while rehiring: {', '.join(sorted(unknown))}.")

    code = next_code(db)
    columns = {c.key: getattr(former, c.key) for c in Employee.__table__.columns if c.key not in {"id", "created_at", "updated_at", "code", "punch", "account_status", "joining_date", "username"}}
    columns.update(changes)
    kept = {key: value for key, value in profile.items() if key not in OWN_TO_OLD_JOB}
    kept["PreviousCode"] = former.code
    kept["_rehireOf"] = {"id": former.id, "code": former.code, "left": str(profile.get("LeavingDate") or (profile.get("_rehire") or {}).get("left") or ""),
                         "reason": str((profile.get("_rehire") or {}).get("reason") or profile.get("LeavingReason") or "")}
    columns["profile"] = kept
    employee = Employee(code=code, punch=code, account_status="Active", username=former.username, **{**columns, "joining_date": str(changes.get("joining_date") or today.isoformat())})
    employee.employment_status = str(changes.get("employment_status") or "Probation")
    db.add(employee)
    db.flush()
    former.profile = {**profile, "_rehiredAs": {"id": employee.id, "code": code, "on": today.isoformat()}}
    # The login follows the person to the new record (still switched off until HR sends the credentials again).
    for user in db.scalars(select(User).where(User.employee_id == former.id, User.role == "employee")):
        user.employee_id, user.is_active = employee.id, False
    return employee


def linked(employee: Employee, other: Employee) -> bool:
    """Whether two records are the same person's old and new employment (so a shared CNIC or email is expected)."""
    a, b = employee.profile or {}, other.profile or {}
    return (a.get("_rehireOf") or {}).get("id") == other.id or (b.get("_rehireOf") or {}).get("id") == employee.id or (a.get("_rehiredAs") or {}).get("id") == other.id or (b.get("_rehiredAs") or {}).get("id") == employee.id


"""Load the baseline data into InovioHCM. Safe to run repeatedly: existing rows are left untouched.

    python scripts/seed.py

Sources: ../src/data/*.json (the verified screen data), backend/seed/employees.json (fictional staff),
and SEED_ADMIN_* from backend/.env for the first super administrator.
"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.permissions import SUPER_ADMIN  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_engine  # noqa: E402
from app.models import Announcement, Department, Employee, ListRecord, Poll, User  # noqa: E402
from app.services import separation_policy  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

DATA = ROOT.parent / "src" / "data"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def iso(value: str) -> str:
    """Convert the on-screen date styles to ISO so range checks and sorting work in the database."""
    for fmt in ("%d-%B-%Y", "%d-%b-%Y", "%d/%B/%Y", "%d/%b/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return value


def csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def stamp(value: str) -> datetime | None:
    try:
        return datetime.strptime(value.strip(), "%d-%b-%Y %I:%M %p")
    except ValueError:
        return None


def seed_departments(db: Session) -> dict[str, Department]:
    for row in load(DATA / "department.json")["rows"]:
        head = "" if row.get("head") in (None, "--") else row["head"]
        existing = db.scalar(select(Department).where(Department.name == row["name"]))
        if existing:
            # Backfill details that were added by later migrations, without touching edited values.
            existing.head = existing.head or head
            existing.created_by = existing.created_by or row.get("createdBy", "")
            existing.modified_by = existing.modified_by or row.get("modifiedBy", "")
            continue
        created = stamp(row.get("createdOn", ""))
        db.add(
            Department(
                name=row["name"],
                code=str(row["code"]),
                is_active=bool(row["active"]),
                head=head,
                created_by=row.get("createdBy", ""),
                modified_by=row.get("modifiedBy", ""),
                **({"created_at": created, "updated_at": stamp(row.get("modifiedOn", "")) or created} if created else {}),
            )
        )
    db.flush()
    return {d.name: d for d in db.scalars(select(Department))}


def seed_employees(db: Session, departments: dict[str, Department]) -> None:
    staff = load(ROOT / "seed" / "employees.json")
    staff.append(
        {
            "code": "21-10-1372",
            "punch": "1372",
            "name": os.environ.get("SEED_ADMIN_NAME") or "Muhammad Umair",
            "cnic": "--",
            "emirates": "--",
            "username": os.environ.get("SEED_ADMIN_EMAIL") or "muhammad.umair@inoviotech.com",
            "accountStatus": "Active",
            "employmentStatus": "Permanent",
            "country": "Pakistan",
            "province": "Sindh",
            "city": "Karachi",
            "station": "NTP INV",
            "department": "Development Department",
            "designation": "Senior React js Developer",
            "role": "Super Admin",
        }
    )
    for item in staff:
        if db.scalar(select(Employee).where(Employee.code == item["code"])):
            continue
        department = departments.get(item.get("department", ""))
        db.add(
            Employee(
                code=item["code"],
                punch=item.get("punch", ""),
                name=item["name"],
                cnic=item.get("cnic", ""),
                emirates_id=item.get("emirates", ""),
                username=item.get("username", ""),
                account_status=item.get("accountStatus", "Active"),
                employment_status=item.get("employmentStatus", "Permanent"),
                country=item.get("country", ""),
                province=item.get("province", ""),
                city=item.get("city", ""),
                area=item.get("area", ""),
                station=item.get("station", ""),
                department_id=department.id if department else None,
                sub_department=item.get("sub", ""),
                employee_group=item.get("group", ""),
                designation=item.get("designation", ""),
                division=item.get("division", ""),
                grade=item.get("grade", ""),
                joining_date=iso(item.get("joining", "")),
                vendor=item.get("vendor", ""),
                role_name=item.get("role", "Employee"),
                manual_attendance=bool(item.get("mAtt", False)),
                web_attendance=bool(item.get("wAtt", True)),
                reports_to=item.get("reportsTo", ""),
                birthday=item.get("birthday", ""),
                anniversary=item.get("anniversary", ""),
            )
        )
    db.flush()


PLACEHOLDER_WORDS = ("change", "password", "example", "secret", "admin", "inovio", "your", "replace", "todo", "xxxx", "1234", "qwerty")


def weak_admin_password(password: str, email: str = "") -> str:
    """Why a password must not become the first super administrator's ("" = it may): too short, too simple, or a placeholder somebody left in the .env file."""
    from app.schemas.auth import strong_password

    if len(password) < 12:
        return "is shorter than 12 characters"
    try:
        strong_password(password)
    except ValueError as reason:
        return str(reason)
    lowered = password.lower()
    if any(word in lowered for word in PLACEHOLDER_WORDS) or (email and email.split("@")[0].lower() in lowered):
        return "looks like a placeholder or contains an obvious word"
    return ""


def seed_admin(db: Session) -> None:
    email = (os.environ.get("SEED_ADMIN_EMAIL") or "").strip().lower()
    password = os.environ.get("SEED_ADMIN_PASSWORD") or ""
    if not email or not password:
        print("SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD not set: no user created.")
        return
    problem = weak_admin_password(password, email)
    if problem:
        print(f"SEED_ADMIN_PASSWORD {problem}: no user created. Set a password of 12 or more characters with letters and digits that is not an example value.")
        return
    if db.scalar(select(User).where(User.email == email)):
        print(f"user {email}: already exists, password left unchanged")
        return
    employee = db.scalar(select(Employee).where(Employee.code == "21-10-1372"))
    db.add(
        User(
            email=email,
            full_name=os.environ.get("SEED_ADMIN_NAME") or "Muhammad Umair",
            password_hash=hash_password(password),
            role=SUPER_ADMIN,
            employee_id=employee.id if employee else None,
        )
    )
    print(f"user {email}: created as {SUPER_ADMIN}")


def seed_announcements(db: Session) -> None:
    for row in load(DATA / "announcement.json")["rows"]:
        if db.scalar(select(Announcement).where(Announcement.title == row["title"])):
            continue
        db.add(
            Announcement(
                title=row["title"],
                kind=row["type"],
                description=row["detail"],
                start_date=iso(row["start"]),
                end_date=iso(row["end"]),
                audience={
                    key: row.get(key, "")
                    for key in ("gender", "employeeStatus", "country", "province", "city", "area", "station", "department", "designation", "group")
                },
                exempted=csv(row.get("exempted", "")),
                file_name=row.get("fileName", ""),
                added_by=row.get("createdBy", ""),
            )
        )


def seed_polls_and_records(db: Session) -> None:
    screens = load(DATA / "workScreens.json")
    for route, spec in screens.items():
        if spec.get("kind") != "list" or not spec.get("rows"):
            continue
        if route == "/Poll":
            for title, _start, end, status, added_by in spec["rows"]:
                if not db.scalar(select(Poll).where(Poll.title == title)):
                    db.add(Poll(title=title, ends_on=iso(end), status=status, added_by=added_by, options=["Day shift", "Night shift", "No preference"] if "shift" in title.lower() else ["Yes", "No"]))
            # The Poll screen is a generic list in the UI, so its rows are stored as records too.
        key = route.lstrip("/")  # URL-safe screen key, e.g. "gazettedHolidays"
        if db.scalar(select(ListRecord).where(ListRecord.screen == key).limit(1)):
            continue
        columns = spec.get("columns", [])
        status_at = columns.index("Status") if "Status" in columns else None
        for cells in spec["rows"]:
            status = str(cells[status_at]) if status_at is not None and status_at < len(cells) else ""
            db.add(ListRecord(screen=key, cells=cells, status=status))


def seed_constants(db: Session) -> None:
    """Initial values for Organization > Constant. A constant that already has rows is left alone."""
    spec = load(ROOT / "seed" / "constants.json")
    activatable = set(spec["active"])
    for constant_id, rows in spec["data"].items():
        screen = f"constant-{constant_id}"
        if db.scalar(select(ListRecord).where(ListRecord.screen == screen).limit(1)):
            continue
        for cells in rows:
            db.add(ListRecord(screen=screen, cells=cells, status="Active" if constant_id in activatable else ""))


def seed_catalogs(db: Session) -> None:
    """Attendance and Leave settings lists (shifts, reason types, leave types). A catalog that has rows is left alone."""
    spec = load(ROOT / "seed" / "catalogs.json")
    active = set(spec.get("_active", []))
    for screen, rows in spec.items():
        if screen.startswith("_") or db.scalar(select(ListRecord).where(ListRecord.screen == screen).limit(1)):
            continue
        for cells in rows:
            db.add(ListRecord(screen=screen, cells=cells, status="Active" if screen in active else ""))


def main() -> int:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("SEED_") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key, value)
    get_settings()
    with Session(get_engine()) as db:
        departments = seed_departments(db)
        seed_employees(db, departments)
        seed_admin(db)
        seed_announcements(db)
        seed_polls_and_records(db)
        seed_constants(db)
        seed_catalogs(db)
        separation_policy.seed(db)
        db.commit()
        for model in (Department, Employee, User, Announcement, Poll, ListRecord):
            count = len(db.scalars(select(model)).all())
            print(f"{model.__tablename__}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

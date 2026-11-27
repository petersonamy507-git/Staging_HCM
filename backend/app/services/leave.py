"""Leave arithmetic shared by the leave request form, its validation and the leave summary.

Working days are Monday to Friday, minus the gazetted holidays saved on Organization > Gazetted Holidays (rows under
the `gazettedHolidays` screen, date in the second cell as "23-Mar-2026"). Entitlements come from the imported
Employee Leave Quota rows; days taken and pending add the leave requests filed in this application.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LeaveQuota, ListRecord

LEAVE_SCREEN = "req:leave-request"
HOLIDAY_SCREEN = "gazettedHolidays"
APPROVED = {"Approved", "Forcefully Approved"}


_DAY_FORMATS = ("%Y-%m-%d", "%d-%b-%Y", "%d/%b/%Y", "%d-%m-%Y", "%d-%b-%y", "%d/%m/%Y", "%d %B %Y", "%d %b %Y", "%d-%B-%Y")


@lru_cache(maxsize=100_000)
def _parse_day(text: str) -> date | None:
    if len(text) == 10 and text[4] == "-" and text[7] == "-" and text.replace("-", "").isdigit():
        try:
            return date.fromisoformat(text)  # the common case, without trying nine formats (strptime is slow: a dashboard parsed 6,600 dates in 0.8 s)
        except ValueError:
            pass
    for fmt in _DAY_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def parse_day(value: str | None) -> date | None:
    """A date written in any of the formats the imports and forms use, else None. Answers are remembered (a pure function of the text)."""
    return _parse_day((value or "").strip())


class HolidayCalendar(set):
    """Every holiday date (so `day in calendar` says "somebody has this day off"), plus which stations each one is for.

    A holiday with no station (or ALL) is for everyone; otherwise only for the stations listed."""

    def __init__(self) -> None:
        super().__init__()
        self.only: dict[date, set[str]] = {}
        self._cache: dict[str, set[date]] = {}

    def add_holiday(self, day: date, stations: str) -> None:
        named = {part.strip().lower() for part in stations.replace(";", ",").split(",") if part.strip() and part.strip().lower() not in ("all", "--", "--all--")}
        self.add(day)
        if not named:
            self.only[day] = set()  # everyone
        elif self.only.get(day) != set():
            self.only.setdefault(day, set()).update(named)

    def for_station(self, station: str) -> set[date]:
        key = (station or "").strip().lower()
        if key not in self._cache:
            self._cache[key] = {day for day in self if not self.only.get(day) or key in self.only[day]}
        return self._cache[key]


def holidays(db: Session) -> HolidayCalendar:
    found = HolidayCalendar()
    rows = db.scalars(select(ListRecord).where(ListRecord.screen == HOLIDAY_SCREEN, ListRecord.is_deleted.is_(False)))
    for row in rows:
        if row.status == "Inactive" or not isinstance(row.cells, list) or len(row.cells) < 2:
            continue
        day = parse_day(str(row.cells[1]))
        if day:
            found.add_holiday(day, str(row.cells[2]) if len(row.cells) > 2 else "")
    return found


# Company rule: while on probation or serving notice an employee may only take sick leave (with the manager's approval).
RESTRICTED_STATUSES = {"probation", "probationary", "notice period"}
ONLY_WHILE_RESTRICTED = "sick"
LEAVE_TYPE_SCREEN = "catalog-leave-type"


def leave_type_cells(db: Session, name: str) -> list | None:
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == LEAVE_TYPE_SCREEN, ListRecord.is_deleted.is_(False))):
        if isinstance(row.cells, list) and row.cells and str(row.cells[0]).strip().lower() == name.strip().lower():
            return row.cells
    return None


def _at(cells: list, index: int, default: str = "") -> str:
    return str(cells[index]) if len(cells) > index and cells[index] not in (None, "") else default


def policy_problem(db: Session, employee, leave_type: str, days: Decimal, values: dict) -> str:
    """The first company rule this leave request breaks (restricted status, gender, confirmation, supporting document), or ''."""
    status = (employee.employment_status or "").strip().lower() if employee else ""
    if status in RESTRICTED_STATUSES and ONLY_WHILE_RESTRICTED not in leave_type.lower():
        return f"During {employee.employment_status} only sick leave can be applied for."
    cells = leave_type_cells(db, leave_type)
    if not cells:
        return ""
    gender = _at(cells, 5, "--ALL--")
    known = ((employee.profile or {}).get("Gender") or "").strip() if employee else ""
    if gender in ("Male", "Female") and known and known != gender:
        return f"{leave_type} is only for {gender.lower()} employees."
    if _at(cells, 15) == "From Confirmation Date" and status in RESTRICTED_STATUSES:
        return f"{leave_type} can be taken once you are confirmed."
    try:
        needs_document = Decimal(_at(cells, 21, "0") or "0")
    except ArithmeticError:
        needs_document = Decimal(0)
    if needs_document > 0 and days >= needs_document and not str(values.get("Attachment") or "").strip():
        return f"{leave_type} of {needs_document.normalize():f} day(s) or more needs a supporting document. Attach it to the request."
    return ""


def working_days(db: Session, start: date, end: date, duration: str = "Full Day") -> Decimal:
    if end < start:
        return Decimal(0)
    off = holidays(db)
    count = 0
    day = start
    while day <= end:
        if day.weekday() < 5 and day not in off:
            count += 1
        day += timedelta(days=1)
    if duration == "Half Day":
        return Decimal("0.5") if count else Decimal(0)
    if duration == "Quarter Day":
        return Decimal("0.25") if count else Decimal(0)
    return Decimal(count)


@dataclass
class Line:
    leave_type: str
    entitled: Decimal = Decimal(0)
    taken: Decimal = Decimal(0)
    pending: Decimal = Decimal(0)
    club_sandwich: Decimal = Decimal(0)
    carried_over: Decimal = Decimal(0)
    compensatory: Decimal = Decimal(0)
    penalty: Decimal = Decimal(0)
    period: tuple[date | None, date | None] = field(default=(None, None))

    @property
    def balance(self) -> Decimal:
        return self.entitled + self.carried_over + self.compensatory - self.taken - self.penalty

    @property
    def available(self) -> Decimal:
        return self.balance - self.pending - self.club_sandwich


def _quotas(db: Session, employee_id: int, on: date) -> list[LeaveQuota]:
    rows = list(db.scalars(select(LeaveQuota).where(LeaveQuota.employee_id == employee_id)))
    current = [q for q in rows if q.quota_start and q.quota_end and q.quota_start <= on <= q.quota_end]
    if current:
        return current
    # No quota year covers the date: use the most recent year imported for the employee.
    latest = max((q.quota_end for q in rows if q.quota_end), default=None)
    return [q for q in rows if q.quota_end == latest] if latest else rows


def summary(db: Session, employee_id: int, on: date, exclude_request: int | None = None) -> list[Line]:
    lines: dict[str, Line] = {}
    for q in _quotas(db, employee_id, on):
        lines[q.leave_type] = Line(
            q.leave_type, entitled=Decimal(q.allowed), taken=Decimal(q.taken), pending=Decimal(q.pending),
            club_sandwich=Decimal(q.club_sandwich), carried_over=Decimal(q.carried_over), compensatory=Decimal(q.compensatory),
            penalty=Decimal(q.penalty), period=(q.quota_start, q.quota_end),
        )
    requests = db.scalars(select(ListRecord).where(ListRecord.screen == LEAVE_SCREEN, ListRecord.is_deleted.is_(False)))
    for row in requests:
        if row.id == exclude_request or not row.cells or not isinstance(row.cells[0], dict):
            continue
        data = row.cells[0]
        if str(data.get("employeeId")) != str(employee_id):
            continue
        values = data.get("values") or {}
        kind = str(values.get("LeaveType") or "")
        line = lines.get(kind)
        if line is None:
            continue
        start, end = line.period
        day = parse_day(values.get("FromDate"))
        if start and end and day and not start <= day <= end:
            continue
        try:
            days = Decimal(str(values.get("Days") or 0))
        except ArithmeticError:
            days = Decimal(0)
        if row.status in APPROVED:
            line.taken += days
        elif row.status == "Pending":
            line.pending += days
    return sorted(lines.values(), key=lambda line: line.leave_type)

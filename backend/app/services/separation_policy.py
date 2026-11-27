"""The company's Separation Reasons Glossary: what each reason for leaving means for rehiring, cooling off and notice.

The glossary is the Resign Reason constant (Organization > Constant), one row per reason, so HR can change it:
``[reason, category, rehire, cooling off, cooling off when notice is not served, notice deduction, definition, comments]``.

* Voluntary (a resignation): the cooling-off period before the person may be rehired is the first one when the notice was
  served or waived off, the second when it was not served. Not serving the notice also costs one salary.
* Involuntary (a termination): the reason decides rehire eligibility, the cooling-off period ("Permanently" for the severe ones)
  and whether one salary is deducted for notice.
"""

from __future__ import annotations

import calendar
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ListRecord
from app.services import leave as leave_service

SCREEN = "constant-resign-type"
SEED = Path(__file__).resolve().parents[2] / "seed" / "separation_reasons.json"
CATEGORY = {"Resignation": "Voluntary", "Termination": "Involuntary"}
REASON_KEY = {"Voluntary": "ResignReason", "Involuntary": "TerminationReason"}
NOTICE_STATUSES = ("Served", "Waived Off", "Not Served")
PLACEHOLDERS = {"Voluntarily", "Involuntarily", "Other"}  # what the constant held before the glossary
NEEDS_APPROVAL = {"Personal Reason", "Misconduct/Policy Breach- Other"}  # the glossary asks for management approval


def seed(db: Session) -> dict[str, int]:
    """Load the glossary into the Resign Reason constant: new reasons are added, the reasons already there are brought up to date,
    and the old placeholder values are removed when no request uses them. Safe to repeat."""
    rows = json.loads(SEED.read_text(encoding="utf-8"))["rows"]
    existing = {(str(r.cells[0]), str(r.cells[1]) if len(r.cells) > 1 else ""): r for r in db.scalars(select(ListRecord).where(ListRecord.screen == SCREEN, ListRecord.is_deleted.is_(False))) if r.cells}
    added = updated = 0
    for cells in rows:
        row = existing.get((cells[0], cells[1]))
        if row is None:
            db.add(ListRecord(screen=SCREEN, cells=cells, status="Active", created_by="Separation glossary"))
            added += 1
        elif row.cells != cells:
            row.cells = cells
            updated += 1
    used = {str((r.cells[0].get("values") or {}).get("ResignReason")) for r in db.scalars(select(ListRecord).where(ListRecord.screen.like("req:%"))) if r.cells and isinstance(r.cells[0], dict)}
    removed = 0
    for row in list(existing.values()):
        if str(row.cells[0]) in PLACEHOLDERS and len(row.cells) < 2 and str(row.cells[0]) not in used:
            row.is_deleted = True
            removed += 1
    db.flush()
    return {"separation reasons added": added, "refreshed": updated, "old placeholders removed": removed}


def reasons(db: Session) -> dict[tuple[str, str], list[str]]:
    """(category, reason) -> the constant's cells, padded to the full width."""
    found: dict[tuple[str, str], list[str]] = {}
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == SCREEN, ListRecord.is_deleted.is_(False))):
        if row.status == "Inactive" or not isinstance(row.cells, list) or len(row.cells) < 2:
            continue
        cells = [str(c or "") for c in row.cells] + [""] * 8
        found[(cells[1], cells[0])] = cells
    return found


def months_of(period: str) -> int | None:
    """Months in a cooling-off period ('3 Months' -> 3, '1 Year' -> 12, '1 Year / 6 Months' -> 12); None when there is none or it is permanent."""
    found = re.search(r"(\d+)\s*(year|month)", period, re.I)
    if not found:
        return None
    return int(found.group(1)) * (12 if found.group(2).lower() == "year" else 1)


def add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _glossary_in_use(db: Session) -> bool:
    return any(True for _ in reasons(db))


def notice_status(values: dict[str, Any]) -> str:
    """Served, Waived Off or Not Served. Without a recorded answer the dates decide: one month between the notice and the last day is served."""
    given = str(values.get("NoticeStatus") or "")
    if given in NOTICE_STATUSES:
        return given
    resigned, leaving = leave_service.parse_day(values.get("ResignationDate")), leave_service.parse_day(values.get("LeavingDate"))
    if resigned and leaving and (leaving - resigned).days < 30:
        return "Not Served"
    return "Served"


def check_request(db: Session, screen: str, data: dict[str, Any]) -> None:
    """An exit (resignation or termination) needs a reason of its category; a resignation request needs a voluntary one."""
    values = data.get("values") or {}
    if screen == "employee-resignation":
        category, key = "Voluntary", "ResignReason"
    elif screen == "employee-exit" and values.get("ExitType") in CATEGORY:
        category = CATEGORY[values["ExitType"]]
        key = REASON_KEY[category]
    else:
        return
    if not _glossary_in_use(db):
        return
    reason = str(values.get(key) or "")
    if not reason:
        raise ValueError(f"Choose the {category.lower()} separation reason.")
    if (category, reason) not in reasons(db):
        raise ValueError(f"'{reason}' is not a {category.lower()} separation reason.")
    if screen == "employee-exit" and category == "Voluntary" and values.get("NoticeStatus") not in NOTICE_STATUSES:
        raise ValueError("Say whether the notice period was served, waived off or not served.")


def evaluate(db: Session, values: dict[str, Any]) -> dict[str, Any] | None:
    """The consequences of the chosen reason, or None when the exit has no glossary reason."""
    category = CATEGORY.get(str(values.get("ExitType") or ""))
    if category is None:
        return None
    reason = str(values.get(REASON_KEY[category]) or "")
    cells = reasons(db).get((category, reason))
    if cells is None:
        return None
    _name, _category, rehire, cooling, unserved, deduction, definition, comments = cells[:8]
    status = notice_status(values) if category == "Voluntary" else ""
    if category == "Voluntary" and status == "Not Served":
        cooling = unserved or cooling
    leaving = leave_service.parse_day(values.get("LeavingDate"))
    permanent = cooling.strip().lower().startswith("permanent")
    months = months_of(cooling)
    eligible = "Yes" if rehire == "Yes" else "No"
    return {
        "category": category, "reason": reason, "definition": definition, "comments": comments, "rehire": eligible, "cooling": cooling or "N/A", "permanent": permanent,
        "rehireAfter": add_months(leaving, months).isoformat() if eligible == "Yes" and months and leaving else "",
        "noticeStatus": status, "noticeDeduction": (status == "Not Served") if category == "Voluntary" else deduction == "Yes",
        "needsApproval": reason in NEEDS_APPROVAL, "blacklist": reason == "Blacklisted",
    }


def apply(db: Session, data: dict[str, Any]) -> None:
    """Store the consequences on the exit and let them decide the rehire answer."""
    values = dict(data.get("values") or {})
    outcome = evaluate(db, values)
    if outcome is None:
        return
    values["RehireEligible"] = outcome["rehire"]
    data["values"] = values
    data["policy"] = outcome


def rehire_problem(profile: dict[str, Any] | None, today: date | None = None) -> str:
    """Why a former employee cannot be rehired today ('' when they can)."""
    flags = profile or {}
    remembered = flags.get("_rehire") or {}
    if flags.get("_watch") == "Blacklist":
        return "is not eligible for rehire (blacklisted)"
    if remembered.get("eligible") == "No":
        return "is not eligible for rehire" + (f" ({remembered['reason']})" if remembered.get("reason") else "")
    after = leave_service.parse_day(remembered.get("after"))
    if after and (today or date.today()) < after:
        return f"can be rehired from {after.strftime('%d-%b-%Y')} (cooling-off period)"
    return ""

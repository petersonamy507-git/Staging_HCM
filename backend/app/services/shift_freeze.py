"""When Shift Plan start/end (or overnight flags) change, keep only older cycles on the old times.

The attendance engine looks up schedule windows live from ``catalog-shift`` by name. Editing a shift
must apply across the open pay cycle (26→25), so Scheduled Hrs / Late on that chart follow the update.
Days before the cycle start are frozen on an Inactive snapshot; the live shift keeps the new times for
every day from the cycle 26th onward.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.models import ListRecord, ScheduleTemplate, ShiftOverride
from app.services.attendance import SHIFT_SCREEN

# cell indexes that define the scheduled window (see docs/06-logics/attendance.md)
_TIMING = (2, 3, 6, 7)  # start, end, prevDay, nextDay


def timing_changed(old_cells: list | None, new_cells: list | None) -> bool:
    old = old_cells if isinstance(old_cells, list) else []
    new = new_cells if isinstance(new_cells, list) else []
    for index in _TIMING:
        left = str(old[index]) if index < len(old) else ""
        right = str(new[index]) if index < len(new) else ""
        if left != right:
            return True
    return False


def _snapshot_name(db: Session, base: str, effective: date) -> str:
    stem = f"{base} · until {effective.isoformat()}"
    have = {
        str(row.cells[0])
        for row in db.scalars(select(ListRecord).where(ListRecord.screen == SHIFT_SCREEN, ListRecord.is_deleted.is_(False)))
        if isinstance(row.cells, list) and row.cells
    }
    if stem not in have:
        return stem
    n = 2
    while f"{stem} #{n}" in have:
        n += 1
    return f"{stem} #{n}"


def freeze_past_uses(db: Session, *, old_name: str, old_cells: list, effective: date, actor: str) -> str | None:
    """Point past template/override days that used ``old_name`` at an Inactive snapshot of ``old_cells``.

    Returns the snapshot name when anything was remapped, else None.
    """
    if not old_name or not isinstance(old_cells, list) or len(old_cells) < 4:
        return None

    past_hits = False
    for template in db.scalars(select(ScheduleTemplate)):
        for day_num, shift in (template.days or {}).items():
            if shift != old_name:
                continue
            try:
                day = date(template.year, template.month, int(day_num))
            except (TypeError, ValueError):
                continue
            if day < effective:
                past_hits = True
                break
        if past_hits:
            break
    if not past_hits:
        past_hits = db.scalar(
            select(ShiftOverride.id).where(ShiftOverride.shift == old_name, ShiftOverride.day < effective).limit(1)
        ) is not None
    if not past_hits:
        return None

    snap = _snapshot_name(db, old_name, effective)
    cells = list(old_cells)
    cells[0] = snap
    db.add(ListRecord(screen=SHIFT_SCREEN, cells=cells, status="Inactive", created_by=actor, modified_by=actor))

    for template in db.scalars(select(ScheduleTemplate)):
        days = dict(template.days or {})
        dirty = False
        for day_num, shift in list(days.items()):
            if shift != old_name:
                continue
            try:
                day = date(template.year, template.month, int(day_num))
            except (TypeError, ValueError):
                continue
            if day < effective:
                days[str(day_num)] = snap
                dirty = True
        if dirty:
            template.days = days
            template.modified_by = actor
            flag_modified(template, "days")

    for row in db.scalars(select(ShiftOverride).where(ShiftOverride.shift == old_name, ShiftOverride.day < effective)):
        row.shift = snap
        row.modified_by = actor

    return snap

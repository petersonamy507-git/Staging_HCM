"""Biometric punches: raw (punch code, date and time) lines from a device become each employee's sign-in and sign-out for the day.

The sign-in is the first Check-In punch of a shift and the sign-out the last Check-Out punch (`in_out`); punches in between are ignored. A sign-out exists only when
somebody pressed Check-Out on the device: a day with no Check-Out punch has no sign-out and shows as Missing Attendance. Punches that carry no state (a text log, a read
made before states were kept) fall back to the first and the last punch. A day that someone already corrected by hand (an amended attendance, an approved request, an
upload) is never overwritten by the device.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable

from sqlalchemy import insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import AttendanceDay, DevicePunch, Employee, SettingValue
from app.services import attendance as att

log = logging.getLogger("inoviohcm.punches")
SETTINGS = "biometric"
MANUAL_SOURCES = {"amend", "request", "upload"}
MAX_LINES = 50_000
LEAD_HOURS = 4  # how long before a shift starts a punch is already its thumb in
LATE_HOURS = 5  # how long after a shift ends a punch is still its thumb out
OFF_DAY_OUT_HOURS = 8  # how long after a night shift ends a lone Check-Out on the following day off is still that shift's thumb out
DUPLICATE_SECONDS = 300  # taps this close together are one punch
RAW_CHUNK = 2_000


# The device key (header X-Device-Key of the devices' own push). Only its SHA-256 is kept (`deviceKeyHash`), with the last four characters (`deviceKeyHint`) so a person
# can tell which key is in use: the key itself is shown once, when it is created or replaced, and cannot be read back afterwards. A key stored in plain text by an earlier
# version (`deviceKey`) keeps working and is replaced by its hash the first time it is looked at.
KEY_FIELDS = ("deviceKey", "deviceKeyHash", "deviceKeyHint")
WRONG_KEY_LIMIT, WRONG_KEY_WINDOW = 10, 15 * 60  # wrong keys from one address before it is refused for the rest of the window
_wrong_keys: dict[str, list[float]] = {}
_wrong_guard = threading.Lock()


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _key_rows(db: Session) -> dict[str, SettingValue]:
    return {row.field: row for row in db.scalars(select(SettingValue).where(SettingValue.screen == SETTINGS, SettingValue.field.in_(KEY_FIELDS)))}


def _store_key(db: Session, rows: dict[str, SettingValue], key: str) -> None:
    for field, value in (("deviceKeyHash", _key_hash(key)), ("deviceKeyHint", key[-4:]), ("deviceKey", "")):
        if field in rows:
            rows[field].value = value
        elif value:
            db.add(SettingValue(screen=SETTINGS, field=field, value=value))
    db.flush()


def _stored_hash(db: Session) -> tuple[str, str]:
    """(hash of the key in use, its hint); a key still stored in plain text is replaced by its hash here."""
    rows = _key_rows(db)
    plain = rows["deviceKey"].value if "deviceKey" in rows else ""
    if plain:
        _store_key(db, rows, plain)
        return _key_hash(plain), plain[-4:]
    return (rows["deviceKeyHash"].value if "deviceKeyHash" in rows else ""), (rows["deviceKeyHint"].value if "deviceKeyHint" in rows else "")


def device_key_status(db: Session) -> dict[str, object]:
    found, hint = _stored_hash(db)
    return {"exists": bool(found), "hint": hint}


def new_device_key(db: Session) -> str:
    """Create or replace the device key and return it: the only time it can be read."""
    key = secrets.token_urlsafe(24)
    _store_key(db, _key_rows(db), key)
    return key


def device_key_matches(db: Session, presented: str) -> bool:
    found, _hint = _stored_hash(db)
    return bool(found and presented) and hmac.compare_digest(_key_hash(presented), found)


def wrong_key_blocked(address: str) -> int:
    """Seconds this address still has to wait after too many wrong device keys (0 = not blocked)."""
    now = time.monotonic()
    with _wrong_guard:
        recent = [stamp for stamp in _wrong_keys.get(address, []) if now - stamp < WRONG_KEY_WINDOW]
        if recent:
            _wrong_keys[address] = recent
        else:
            _wrong_keys.pop(address, None)
        return int(WRONG_KEY_WINDOW - (now - recent[0])) + 1 if len(recent) >= WRONG_KEY_LIMIT else 0


def wrong_key_seen(address: str) -> None:
    with _wrong_guard:
        if len(_wrong_keys) > 5000:
            _wrong_keys.clear()  # bounded: a flood of addresses cannot grow it without end
        _wrong_keys.setdefault(address, []).append(time.monotonic())


def parse_time(value: str) -> datetime | None:
    text = value.strip().replace("T", " ")
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def parse_log(text: str) -> list[tuple[str, datetime]]:
    """Lines such as ``123<TAB>2026-03-02 09:01:12<TAB>0<TAB>1`` (the usual ZKTeco export) or ``123,2026-03-02 09:01:12``."""
    found: list[tuple[str, datetime]] = []
    for line in text.splitlines()[:MAX_LINES]:
        parts = [part for part in re.split(r"[\t,;]+|\s{2,}", line.strip()) if part]
        if len(parts) < 2:
            continue
        stamp = parse_time(parts[1]) or (parse_time(f"{parts[1]} {parts[2]}") if len(parts) > 2 else None)
        if stamp:
            found.append((parts[0].strip(), stamp))
    return found


def _stamp(day, clock: str) -> datetime:
    return datetime.combine(day, datetime.strptime(clock, "%H:%M").time())


@dataclass
class ShiftDay:
    """The punches of one scheduled shift (or of a calendar day with no shift) and, when there is a shift, when it starts and ends."""

    stamps: list[datetime] = field(default_factory=list)
    states: dict[datetime, str] = field(default_factory=dict)  # what the device recorded each punch as: "in", "out", "break" or empty
    begins: datetime | None = None
    ends: datetime | None = None


def in_out(day: ShiftDay) -> tuple[datetime | None, datetime | None]:
    """(thumb in, thumb out) of a day. When the device said which punches are Check-Outs: the in is the first Check-In and the out the last Check-Out after it, so no Check-Out
    punch means no out (Missing Attendance), however late the last Check-In is. Otherwise the first and the last punch, whatever lies between them is ignored.

    Taps closer together than DUPLICATE_SECONDS are one punch (a double tap is not a sign-out). One punch is judged by where it falls in its own shift:
    in the first half it is the sign-in, from the middle of the shift on it is the sign-out and the sign-in is missing. With no shift it is the sign-in."""
    ordered = sorted(day.stamps)
    marks = [day.states.get(stamp, "") for stamp in ordered]
    if any(mark in ("in", "out") for mark in marks):
        ins = [stamp for stamp, mark in zip(ordered, marks) if mark in ("in", "")]
        thumb_in = ins[0] if ins else None
        outs = [stamp for stamp, mark in zip(ordered, marks) if mark == "out" and (thumb_in is None or stamp > thumb_in)]
        return thumb_in, (outs[-1] if outs else None)
    first, last = ordered[0], ordered[-1]
    if (last - first).total_seconds() >= DUPLICATE_SECONDS:
        return first, last
    if day.begins and day.ends and first >= day.begins + (day.ends - day.begins) / 2:
        return None, last
    return first, None


def _night_before(instances: list[tuple[date, datetime, datetime]], stamp: datetime) -> date | None:
    """The day of the night shift that ended earlier on the stamp's own calendar day, no more than OFF_DAY_OUT_HOURS before it."""
    for day, begins, ends in reversed(instances):
        if ends <= stamp:
            return day if begins.date() < ends.date() == stamp.date() and stamp - ends <= timedelta(hours=OFF_DAY_OUT_HOURS) else None
    return None


def shift_days(db: Session, employee_id: int, stamps: list[datetime], states: dict[datetime, str] | None = None) -> dict[date, ShiftDay]:
    """Punches grouped by the shift they belong to, found from the person's own shift times.

    A shift owns the punches from LEAD_HOURS before it starts to LATE_HOURS after it ends (never past the halfway point to the neighbouring shift), so a 5, 7 or
    10 hour shift is judged by its own length. The first of them is the thumb in (someone who comes around the shift's start), the last the thumb out; a night shift
    (09:00 PM to 06:00 AM) keeps its morning punch as its thumb out, and that punch is never the next day's thumb in. Days with no shift fall back to the calendar day,
    except a Check-Out on a day off that follows a night shift within OFF_DAY_OUT_HOURS of its end and has no Check-In before it: that is the night shift's late thumb
    out, so the day off stays a weekend instead of becoming Missing Att On Holiday.
    """
    ordered = sorted(set(stamps))
    first, last = ordered[0].date() - timedelta(days=1), ordered[-1].date() + timedelta(days=1)
    plans = att.plan(db, [employee_id], first, last)
    table = att.shifts(db)
    instances: list[tuple[date, datetime, datetime]] = []  # (shift day, starts, ends)
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        shift = table.get(plans[(employee_id, day)].shift or "")
        if shift and shift.start and shift.end:
            begins = _stamp(day, shift.start)
            instances.append((day, begins, begins + timedelta(minutes=shift.minutes)))
    windows: list[tuple[date, datetime, datetime]] = []
    for at, (day, begins, ends) in enumerate(instances):
        low = begins - timedelta(hours=LEAD_HOURS)
        high = ends + timedelta(hours=LATE_HOURS)
        if at:
            low = max(low, instances[at - 1][2] + (begins - instances[at - 1][2]) / 2)
        if at + 1 < len(instances):
            high = min(high, ends + (instances[at + 1][1] - ends) / 2)
        windows.append((day, low, high))
    planned_days = {day for day, _b, _e in instances}
    grouped: dict[date, ShiftDay] = defaultdict(ShiftDay)
    starts = {day: (begins, ends) for day, begins, ends in instances}
    for stamp in ordered:
        owner = next((day for day, low, high in windows if low <= stamp <= high), None)
        if owner is not None:
            grouped[owner].stamps.append(stamp)
            grouped[owner].begins, grouped[owner].ends = starts[owner]
        elif stamp.date() not in planned_days:
            owner = stamp.date()
            night = _night_before(instances, stamp)
            if night is not None and owner not in grouped and states and states.get(stamp) == "out":
                owner = night  # a late Check-Out on the day off after a night shift, with no Check-In before it: that shift's thumb out, the day off stays a weekend
                grouped[owner].begins, grouped[owner].ends = starts[owner]
            grouped[owner].stamps.append(stamp)  # otherwise a day off or without a schedule: the calendar day
        if owner is not None and states and states.get(stamp):
            grouped[owner].states[stamp] = states[stamp]
    return grouped


def store_raw(db: Session, punches: list[tuple[str, datetime, str]], owners: dict[str, Employee], device: str) -> int:
    """Keep every raw punch a device reported (device_punches), once: a punch already held for the same code, time and device is skipped, but learns its state when it had none. Returns how many were new."""
    device = device.strip()[:160]
    wanted: dict[tuple[str, datetime], str] = {}
    for code, stamp, state in punches:
        if code.strip():
            key = (code.strip()[:40], stamp.replace(microsecond=0))
            wanted[key] = state or wanted.get(key, "")
    if not wanted:
        return 0
    low, high = min(stamp for _c, stamp in wanted), max(stamp for _c, stamp in wanted)
    held = {(code, at): (row_id, state) for row_id, code, at, state in db.execute(select(DevicePunch.id, DevicePunch.punch_code, DevicePunch.punched_at, DevicePunch.state).where(DevicePunch.device == device, DevicePunch.punched_at >= low, DevicePunch.punched_at <= high)).all()}
    fresh = [{"punch_code": code, "employee_id": owners[code].id if code in owners else None, "punched_at": stamp, "device": device, "state": state} for (code, stamp), state in sorted(wanted.items()) if (code, stamp) not in held]
    learned = [{"id": held[key][0], "state": state} for key, state in wanted.items() if key in held and state and held[key][1] != state]
    for start in range(0, len(fresh), RAW_CHUNK):
        db.execute(insert(DevicePunch), fresh[start:start + RAW_CHUNK])
    for start in range(0, len(learned), RAW_CHUNK):
        db.execute(update(DevicePunch), learned[start:start + RAW_CHUNK])
    return len(fresh)


def ingest(db: Session, punches: Iterable[tuple], by: str, device: str = "") -> dict:
    """Save the punches, each (code, time) or (code, time, state), as attendance days (device_punches also keeps each raw punch with the name of the device that reported it and its state)."""
    punches = [(item[0], item[1], item[2] if len(item) > 2 else "") for item in punches]
    by_code: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for code, stamp, state in punches:
        by_code[code.strip()].append((stamp.replace(microsecond=0), state))
    # A rehired person is on the device under the number of their former (Inactive) record: when two records share a punch code the Active one owns it.
    holders = sorted(db.scalars(select(Employee).where(Employee.punch != "")), key=lambda e: e.account_status == "Active")
    owners = {e.punch.strip(): e for e in holders if e.punch.strip()}
    try:
        with db.begin_nested():
            raw_saved = store_raw(db, punches, owners, device)
    except SQLAlchemyError:  # the device_punches migration is not applied yet: attendance must still be saved
        log.warning("raw punches were not stored (is the device_punches migration applied?)", exc_info=True)
        raw_saved = 0
    saved = kept_manual = 0
    unknown = sorted(code for code in by_code if code not in owners)
    touched: dict[int, list[date]] = defaultdict(list)
    for code, marked in by_code.items():
        employee = owners.get(code)
        if employee is None:
            continue
        stamps = [stamp for stamp, _state in marked]
        # Devices are read again and again, and some punches stop being reported (a device reset): what earlier reads saved stays part of the pool, and is grouped afresh.
        held = list(db.scalars(select(AttendanceDay).where(
            AttendanceDay.employee_id == employee.id, AttendanceDay.source == "device",
            AttendanceDay.day >= min(stamps).date() - timedelta(days=2), AttendanceDay.day <= max(stamps).date() + timedelta(days=2))))
        states: dict[datetime, str] = {}
        for stamp, state in marked:
            states[stamp] = state or states.get(stamp, "")
        try:
            with db.begin_nested():  # the raw punches kept by earlier reads, with the state each had
                for stamp, state in db.execute(select(DevicePunch.punched_at, DevicePunch.state).where(DevicePunch.punch_code == code, DevicePunch.punched_at >= min(stamps) - timedelta(days=3), DevicePunch.punched_at <= max(stamps) + timedelta(days=4))).all():
                    if not states.get(stamp):
                        states[stamp] = state
        except SQLAlchemyError:  # device_punches or its state column is not there yet
            log.warning("punch states were not read (is the device_punch_state migration applied?)", exc_info=True)
        known = {stamp.replace(second=0) for stamp in states}
        for row in held:  # a day's saved times that no raw punch accounts for (they come without a state)
            for held_date, held_time in ((row.date_in, row.time_in), (row.date_out, row.time_out)):
                if held_date and held_time:
                    at = datetime.combine(held_date, datetime.strptime(held_time, "%H:%M").time())
                    if at not in known:
                        states[at] = ""
        grouped = shift_days(db, employee.id, list(states), states)
        # Only the days these punches concern are written: the pool also holds punches a few days either side for context, and a shift cut by the edge of the pool would
        # otherwise come out with half its punches and overwrite a correct day (one device's read must not damage what another device's punches made).
        first_day, last_day = min(stamps).date() - timedelta(days=1), max(stamps).date() + timedelta(days=1)
        for row in held:
            if row.day not in grouped and first_day <= row.day <= last_day:
                db.delete(row)  # its punches belong to another day now
        db.flush()
        for day, shift_day in grouped.items():
            if not first_day <= day <= last_day:
                continue
            row = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == employee.id, AttendanceDay.day == day))
            if row is not None and row.source in MANUAL_SOURCES and (row.time_in or row.time_out):
                kept_manual += 1
                continue
            if row is None:
                row = AttendanceDay(employee_id=employee.id, day=day)
                db.add(row)
            first, last = in_out(shift_day)
            row.date_in, row.time_in = (first.date(), first.strftime("%H:%M")) if first else (None, "")
            row.date_out, row.time_out = (last.date(), last.strftime("%H:%M")) if last else (None, "")
            row.source, row.modified_by = "device", by
            saved += 1
            touched[employee.id].append(day)
    db.flush()
    return {
        "days_saved": saved, "kept_manual_days": kept_manual, "raw_punches_saved": raw_saved, "unknown_codes": unknown[:50], "unknown_code_count": len(unknown),
        "ids": sorted(touched), "employees": len(touched), "from": min((d for days in touched.values() for d in days), default=None), "to": max((d for days in touched.values() for d in days), default=None),
    }

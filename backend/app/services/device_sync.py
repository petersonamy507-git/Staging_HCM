"""Reading the punches of the biometric devices listed in Biometric Device Settings, on request and every few minutes in the background."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models import ListRecord
from app.services import audit
from app.services import zk_device

log = logging.getLogger("inoviohcm.devices")
DEVICE_SCREEN = "org-biometric-device"
EARLIEST = datetime(2015, 1, 1)  # a device whose clock was never set stamps its punches in 2000: those cannot be real days


def device_rows(db: Session) -> list[ListRecord]:
    return list(db.scalars(select(ListRecord).where(ListRecord.screen == DEVICE_SCREEN, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)))


def address_of(row: ListRecord) -> tuple[str, int, str]:
    """The device's address on the company network (cells: IP, Port, DeviceType, Station, Password, LastSync, Name, PublicAddress)."""
    cells = [*(row.cells or []), "", "", "", "", "", "", "", ""]
    try:
        port = int(str(cells[1]).strip() or 4370)
    except ValueError:
        raise zk_device.DeviceError("The device port must be a number.") from None
    return str(cells[0]).strip(), port, str(cells[4])


def addresses_of(row: ListRecord) -> list[tuple[str, int, str]]:
    """Where to try, in order: the address on the company network, then the public address its site forwards (host:port) when one is kept."""
    host, port, password = address_of(row)
    found = [(host, port, password)]
    cells = [*(row.cells or []), "", "", "", "", "", "", "", ""]
    public = str(cells[7]).strip()
    if public:
        phost, _, pport = public.partition(":")
        try:
            found.append((phost.strip(), int(pport or 4370), password))
        except ValueError:
            raise zk_device.DeviceError("The public address must be host:port, for example 113.203.239.254:52561.") from None
    return found


def with_each_address(row: ListRecord, action):
    """Run `action(host, port, password)` on the first address that answers; the last error is raised when none does."""
    problem: zk_device.DeviceError | None = None
    for host, port, password in addresses_of(row):
        try:
            return action(host, port, password)
        except zk_device.DeviceError as error:
            problem = error
    raise problem or zk_device.DeviceError("The device has no address.")


def check_row(row: ListRecord) -> dict[str, Any]:
    """Is this device connected? Tries its network address, then its public address; says which one answered and what the device reported."""
    checked = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        addresses = addresses_of(row)
    except zk_device.DeviceError as error:
        return {"connected": False, "message": str(error), "checked_at": checked}
    problem = "The device has no address."
    for host, port, password in addresses:
        try:
            info = zk_device.probe(host, port, password)
        except zk_device.DeviceError as error:
            problem = str(error)
            continue
        return {"connected": True, "via": f"{host}:{port}", "message": f"Connected through {host}:{port}.", "checked_at": checked, **info}
    return {"connected": False, "message": problem, "checked_at": checked}


def check_rows(rows: list[ListRecord]) -> dict[int, dict[str, Any]]:
    """Check several devices at the same time (one that does not answer must not hold up the others); the same device listed twice is checked once."""
    from concurrent.futures import ThreadPoolExecutor

    # the rows' addresses are read here, in the caller's session; the checks themselves touch no database
    with ThreadPoolExecutor(max_workers=max(1, min(len(rows), 32))) as pool:  # all at once: the wait is then one device's timeout, not a queue of them
        results = list(pool.map(check_row, rows))
    return {row.id: result for row, result in zip(rows, results)}


def device_name(row: ListRecord) -> str:
    """The device's name for reports (cell 6 of its Biometric Device Settings row), else its IP address."""
    cells = [*(row.cells or []), "", "", "", "", "", "", "", ""]
    return str(cells[6]).strip() or str(cells[0]).strip()


def sync_row(db: Session, row: ListRecord, save: Any, by: str, punches: list[tuple[str, datetime]] | None = None) -> dict[str, Any]:
    """Read one device (or use the punches already read) and save them with `save(db, punches, by, device_name)`; the row's Last Sync Date is updated."""
    if punches is None:
        punches = with_each_address(row, zk_device.fetch_punches)
    sensible = [item for item in punches if EARLIEST <= item[1] <= datetime.now() + timedelta(days=1)]
    result = save(db, sensible, by, device_name(row)) if sensible else {"days_saved": 0, "kept_manual_days": 0, "unknown_codes": [], "unknown_code_count": 0, "employees": 0, "from": None, "to": None}
    result["punches_read"], result["ignored"] = len(punches), len(punches) - len(sensible)
    cells = [*(row.cells or []), "", "", "", "", "", "", "", ""]
    cells[5] = datetime.now().strftime("%Y-%m-%d")
    row.cells = cells[:8]  # IP, Port, Type, Station, Password, Last Sync, Name, Public Address
    return result


def _save(db: Session, punches: list[tuple[str, datetime]], by: str, device: str = "") -> dict[str, Any]:
    from app.api.v1.endpoints.attendance import _save_punches

    return _save_punches(db, punches, by, device)


def sync_all() -> None:
    """One round over every active device. The devices are read at the same time (a site that cannot be reached must not hold up the others), the
    punches are saved one device after the other; a device that cannot be reached is logged and skipped."""
    from concurrent.futures import ThreadPoolExecutor

    with Session(get_engine()) as db:
        rows = [row for row in device_rows(db) if row.status != "Inactive"]
        seen: set[tuple[str, int]] = set()
        unique = []
        for row in rows:  # the same device listed twice is read once
            try:
                key = address_of(row)[:2]
            except zk_device.DeviceError:
                key = (str(row.id), 0)
            if key not in seen:
                seen.add(key)
                unique.append(row)

        def read(row: ListRecord):
            try:
                return with_each_address(row, zk_device.fetch_punches)
            except Exception as error:  # noqa: BLE001 - reported below, one device must not stop the others
                return error

        with ThreadPoolExecutor(max_workers=8) as pool:
            reads = list(pool.map(read, unique))
        for row, punches in zip(unique, reads):
            name = (row.cells[6] if len(row.cells or []) > 6 and row.cells[6] else row.cells[0] if row.cells else row.id)
            if isinstance(punches, zk_device.DeviceError):
                log.warning("device %s: %s", name, punches)
                continue
            if isinstance(punches, Exception):
                log.error("device %s failed: %s", name, punches)
                continue
            try:
                result = sync_row(db, row, _save, "Biometric device", punches)
                if result["punches_read"]:
                    audit.record(db, None, "device_sync", "attendance", row.id, {key: value for key, value in result.items() if key != "unknown_codes"})
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()
                log.exception("device sync failed for %s", name)


def start(minutes: int) -> None:
    """Start the background reader (a daemon thread, so it never keeps the server from stopping)."""

    def loop() -> None:
        time.sleep(30)  # let the server finish starting
        while True:
            try:
                sync_all()
            except Exception:  # noqa: BLE001
                log.exception("device sync round failed")
            time.sleep(max(1, minutes) * 60)

    threading.Thread(target=loop, name="device-sync", daemon=True).start()
    log.info("Reading the biometric devices every %s minute(s)", minutes)

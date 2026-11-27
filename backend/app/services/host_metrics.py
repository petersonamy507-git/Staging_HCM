"""A live reading of this computer and of the website, for the System dashboard.

Taken when the page asks. Nothing is stored, and the answer never includes environment variables, the command line,
passwords or the database connection string. CPU percent uses psutil when it is installed; RAM and disks still answer without it.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import threading
import time
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.permissions import ROLE_PERMISSIONS
from app.models import User
from app.services import access, request_meter

try:
    import psutil
except ImportError:  # the stress tool lists it; the app still answers RAM and disks without it
    psutil = None

_APP_STARTED = time.time()
if psutil is not None:
    psutil.cpu_percent(None)
    psutil.Process().cpu_percent(None)


def may_see(user: User) -> bool:
    """The system administrator (permissions are *) and the hidden developer. Not a checkbox on a role template (decision 72)."""
    granted = getattr(user, "effective", None)
    if granted is None:
        granted = ROLE_PERMISSIONS.get(user.role, set())
    return access.is_developer(user) or "*" in granted


def _mb(value: float) -> float:
    return round(value / 2**20, 1)


def _windows_memory() -> dict | None:
    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    total, avail = status.ullTotalPhys, status.ullAvailPhys
    return {"total_mb": _mb(total), "used_mb": _mb(total - avail), "available_mb": _mb(avail), "percent": round(float(status.dwMemoryLoad), 1)}


def _linux_memory() -> dict | None:
    try:
        info: dict[str, int] = {}
        with open("/proc/meminfo", encoding="ascii") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                number = rest.strip().split()[0]
                if number.isdigit():
                    info[key] = int(number) * 1024
        total = info.get("MemTotal") or 0
        avail = info.get("MemAvailable") or info.get("MemFree") or 0
        if not total:
            return None
        return {"total_mb": _mb(total), "used_mb": _mb(total - avail), "available_mb": _mb(avail), "percent": round((total - avail) / total * 100, 1)}
    except OSError:
        return None


def _memory() -> dict:
    if psutil is not None:
        mem = psutil.virtual_memory()
        return {"total_mb": _mb(mem.total), "used_mb": _mb(mem.used), "available_mb": _mb(mem.available), "percent": round(mem.percent, 1)}
    found = _windows_memory() if os.name == "nt" else _linux_memory()
    return found or {"total_mb": None, "used_mb": None, "available_mb": None, "percent": None}


def _swap() -> dict:
    if psutil is None:
        return {"total_mb": None, "used_mb": None, "percent": None}
    swap = psutil.swap_memory()
    return {"total_mb": _mb(swap.total), "used_mb": _mb(swap.used), "percent": round(swap.percent, 1) if swap.total else 0.0}


def _disks() -> list[dict]:
    rows: list[dict] = []
    if psutil is not None:
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in (part.opts or "") or not part.fstype:
                continue
            try:
                usage = psutil.disk_usage(part.mountpoint)
            except OSError:
                continue
            rows.append({
                "mount": part.mountpoint, "total_gb": round(usage.total / 2**30, 1), "used_gb": round(usage.used / 2**30, 1),
                "free_gb": round(usage.free / 2**30, 1), "percent": round(usage.percent, 1),
            })
            if len(rows) >= 8:
                break
        return rows
    root = os.getcwd()[:3] if os.name == "nt" else "/"
    try:
        usage = shutil.disk_usage(root)
    except OSError:
        return rows
    percent = round(usage.used / usage.total * 100, 1) if usage.total else 0.0
    return [{"mount": root, "total_gb": round(usage.total / 2**30, 1), "used_gb": round(usage.used / 2**30, 1), "free_gb": round(usage.free / 2**30, 1), "percent": percent}]


def _uptime() -> float | None:
    if psutil is not None:
        return round(time.time() - psutil.boot_time(), 1)
    if os.name == "nt":
        return round(ctypes.windll.kernel32.GetTickCount64() / 1000, 1)
    try:
        with open("/proc/uptime", encoding="ascii") as handle:
            return round(float(handle.read().split()[0]), 1)
    except (OSError, ValueError):
        return None


def _host() -> dict:
    cpu = None
    if psutil is not None:
        cpu = round(psutil.cpu_percent(interval=0.1), 1)
    load = None
    if hasattr(os, "getloadavg"):
        try:
            load = [round(value, 2) for value in os.getloadavg()]
        except OSError:
            load = None
    return {
        "name": platform.node()[:80],
        "os": f"{platform.system()} {platform.release()}",
        "cpu_count": os.cpu_count() or 0,
        "cpu_percent": cpu,
        "load_average": load,
        "memory": _memory(),
        "swap": _swap(),
        "disks": _disks(),
        "uptime_seconds": _uptime(),
    }


def _process() -> dict:
    rss, cpu, threads, started = None, None, threading.active_count(), _APP_STARTED
    if psutil is not None:
        proc = psutil.Process()
        rss = _mb(proc.memory_info().rss)
        cpu = round(proc.cpu_percent(None), 1)
        threads = proc.num_threads()
        started = proc.create_time()
    return {
        "pid": os.getpid(),
        "rss_mb": rss,
        "cpu_percent": cpu,
        "threads": threads,
        "uptime_seconds": round(time.time() - started, 1),
        "python": platform.python_version(),
    }


def _pool_number(pool: object, name: str) -> int | None:
    fn = getattr(pool, name, None)
    if not callable(fn):
        return None
    try:
        return int(fn())
    except Exception:
        return None


def _database(db: Session) -> dict:
    from app.db.session import get_engine

    started = time.perf_counter()
    ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        ok = False  # the message can contain the connection string, so it is not returned
    engine = get_engine()
    pool = engine.pool
    return {
        "ok": ok,
        "ping_ms": None if not ok else round((time.perf_counter() - started) * 1000, 2),
        "engine": engine.dialect.name,
        "pool_size": _pool_number(pool, "size"),
        "checked_out": _pool_number(pool, "checkedout"),
        "overflow": _pool_number(pool, "overflow"),
    }


def snapshot(db: Session) -> dict:
    return {
        "taken_at": datetime.now().isoformat(timespec="seconds"),
        "host": _host(),
        "process": _process(),
        "database": _database(db),
        "website": request_meter.snapshot(),
    }

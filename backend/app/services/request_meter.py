"""How this website is answering, kept in memory for the System dashboard.

Each API call leaves method, path (no query string), status and duration. Nothing about a person, a password or a body is kept.
The counts reset when the server process restarts; they are not written to the database.
"""

from __future__ import annotations

import threading
import time
from collections import deque

_lock = threading.Lock()
_started = time.time()
_samples: deque[tuple[float, str, str, int, float]] = deque(maxlen=2000)  # when, method, path, status, seconds
_requests = 0
_errors = 0
_in_flight = 0


def begin() -> float:
    global _in_flight
    with _lock:
        _in_flight += 1
    return time.perf_counter()


def finish(started: float, method: str, path: str, status: int) -> None:
    """Record one answered call. Never raises."""
    global _in_flight, _requests, _errors
    try:
        elapsed = max(0.0, time.perf_counter() - started)
        clean = path.split("?", 1)[0][:200]
        with _lock:
            _in_flight = max(0, _in_flight - 1)
            _requests += 1
            if status >= 500:
                _errors += 1
            _samples.append((time.time(), method[:12], clean, int(status), elapsed))
    except Exception:
        return


def reset() -> None:
    """Tests start from an empty count."""
    global _requests, _errors, _in_flight, _started
    with _lock:
        _samples.clear()
        _requests = 0
        _errors = 0
        _in_flight = 0
        _started = time.time()


def _percentile(durations: list[float], percent: float) -> float | None:
    if not durations:
        return None
    index = min(len(durations) - 1, max(0, int(round((percent / 100) * (len(durations) - 1)))))
    return round(durations[index] * 1000, 1)


def snapshot() -> dict:
    now = time.time()
    with _lock:
        samples = list(_samples)
        requests, errors, in_flight, started = _requests, _errors, _in_flight, _started
    recent = [row for row in samples if now - row[0] <= 60]
    basis = recent or samples
    durations = sorted(row[4] for row in basis)
    buckets = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0}
    for row in samples:
        code = row[3]
        key = "5xx" if code >= 500 else "4xx" if code >= 400 else "3xx" if code >= 300 else "2xx"
        buckets[key] += 1
    own = "/api/v1/dashboard/system"
    slow = sorted((row for row in samples if row[2] != own), key=lambda row: row[4], reverse=True)[:8]
    return {
        "uptime_seconds": round(now - started, 1),
        "requests": requests,
        "errors": errors,
        "in_flight": in_flight,
        "last_minute": len(recent),
        "latency_ms": {
            "avg": round(sum(durations) / len(durations) * 1000, 1) if durations else None,
            "p95": _percentile(durations, 95),
            "max": round(durations[-1] * 1000, 1) if durations else None,
        },
        "by_status": buckets,
        "slowest": [{"method": row[1], "path": row[2], "status": row[3], "ms": round(row[4] * 1000, 1)} for row in slow],
    }

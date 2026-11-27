"""Numbers and judgement for the stress test: percentiles, one summary per load stage, the degradation and breaking points, and the recommendations.

Pure functions on plain dicts (no network, no psutil), so they are unit-tested in tests/test_stress_tools.py.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

# What "still fine" means. Interactive calls (opening a list, the dashboard, notifications) must stay quick; heavy screens (reports, payroll preview, the attendance dashboard, sign-in)
# are allowed longer. A stage that misses the first limits is *degraded*; one that misses the break limits (or whose throughput collapses) is *broken*.
SLO = {"p95_ms": 1000.0, "heavy_p95_ms": 5000.0, "error_rate": 0.01, "break_p95_ms": 5000.0, "break_heavy_p95_ms": 15000.0, "break_error_rate": 0.05, "collapse": 0.5}


@dataclass
class Sample:
    endpoint: str
    latency_ms: float
    status: int  # 0 = no answer (timeout, connection refused or reset)
    error: str = ""
    size: int = 0


def percentile(sorted_values: list[float], p: float) -> float:
    """Linear-interpolated percentile of an ascending list (0 for an empty one)."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    k = (len(sorted_values) - 1) * p / 100
    low, high = math.floor(k), math.ceil(k)
    return sorted_values[low] if low == high else sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (k - low)


def _latency_block(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {"p50": percentile(ordered, 50), "p90": percentile(ordered, 90), "p95": percentile(ordered, 95), "p99": percentile(ordered, 99),
            "max": ordered[-1] if ordered else 0.0, "mean": sum(ordered) / len(ordered) if ordered else 0.0}


def is_error(sample: Sample) -> bool:
    return sample.status == 0 or sample.status >= 400


def _count(values) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        counts[str(value)] = counts.get(str(value), 0) + 1
    return counts


def _avg(rows: list[dict[str, Any]], key: str) -> float:
    found = [row[key] for row in rows if key in row]
    return sum(found) / len(found) if found else 0.0


def summarize_stage(label: str, phase: str, users: int, seconds: float, samples: list[Sample], server: list[dict[str, Any]], heavy: frozenset[str] = frozenset()) -> dict[str, Any]:
    """One row of the report: what `users` virtual users got from the server over `seconds`. `heavy` names the endpoints judged by the looser limit."""
    ok = [s for s in samples if not is_error(s)]
    errors = [s for s in samples if is_error(s)]
    kinds: dict[str, int] = {}
    for s in errors:
        key = s.error or f"HTTP {s.status}"
        kinds[key] = kinds.get(key, 0) + 1
    endpoints: dict[str, dict[str, Any]] = {}
    for name in sorted({s.endpoint for s in samples}):
        mine = [s for s in samples if s.endpoint == name]
        good = [s.latency_ms for s in mine if not is_error(s)] or [s.latency_ms for s in mine]
        endpoints[name] = {"count": len(mine), "errors": sum(1 for s in mine if is_error(s)), "avg_kb": sum(s.size for s in mine) / len(mine) / 1024, **_latency_block(good)}
    cpu = [row["cpu"] for row in server] or [0.0]
    rss = [row["rss_mb"] for row in server] or [0.0]
    return {
        "label": label, "phase": phase, "users": users, "seconds": seconds, "requests": len(samples), "errors": len(errors),
        "error_rate": len(errors) / len(samples) if samples else 0.0, "rps": len(ok) / seconds if seconds else 0.0, "statuses": _count(s.status for s in samples),
        "error_kinds": kinds, "latency": _latency_block([s.latency_ms for s in ok] or [s.latency_ms for s in samples]), "endpoints": endpoints,
        "light": _latency_block([s.latency_ms for s in ok if s.endpoint not in heavy]), "heavy": _latency_block([s.latency_ms for s in ok if s.endpoint in heavy]),
        "error_latency_p50": percentile(sorted(s.latency_ms for s in errors), 50),
        "server": {"cpu_avg": sum(cpu) / len(cpu), "cpu_max": max(cpu), "rss_avg": sum(rss) / len(rss), "rss_max": max(rss),
                   "threads_max": max((row.get("threads", 0) for row in server), default=0), "machine_cpu_avg": _avg(server, "machine_cpu"), "generator_cpu_avg": _avg(server, "generator_cpu")},
    }


def degraded(stage: dict[str, Any], slo: dict[str, float] = SLO) -> bool:
    return stage["light"]["p95"] > slo["p95_ms"] or stage["heavy"]["p95"] > slo["heavy_p95_ms"] or stage["error_rate"] > slo["error_rate"]


def find_limits(ramp: list[dict[str, Any]], slo: dict[str, float] = SLO) -> dict[str, Any]:
    """The numbers a capacity decision needs, from the ramp stages in ascending order of users."""
    peak = max(ramp, key=lambda stage: stage["rps"]) if ramp else None
    sustainable = None
    degradation = None
    breaking = None
    best_before = 0.0
    for stage in ramp:
        if degradation is None and degraded(stage, slo):
            degradation = stage
        if degradation is None:
            sustainable = stage
        broke = stage["error_rate"] > slo["break_error_rate"] or stage["light"]["p95"] > slo["break_p95_ms"] or stage["heavy"]["p95"] > slo["break_heavy_p95_ms"] or (best_before and stage["rps"] < best_before * slo["collapse"])
        if breaking is None and broke:
            breaking = stage
        best_before = max(best_before, stage["rps"])
    return {
        "peak_rps": peak["rps"] if peak else 0.0, "peak_rps_users": peak["users"] if peak else 0,
        "max_sustainable_users": sustainable["users"] if sustainable else 0, "max_sustainable_rps": sustainable["rps"] if sustainable else 0.0,
        "degradation_users": degradation["users"] if degradation else None, "breaking_users": breaking["users"] if breaking else None,
        "reached_degradation": degradation is not None, "reached_breaking": breaking is not None, "slo": slo,
    }


def memory_slope_mb_per_min(series: list[dict[str, Any]]) -> float:
    """Least-squares growth of the server's memory over a series of samples with `t` (seconds) and `rss_mb`."""
    if len(series) < 3:
        return 0.0
    n = len(series)
    mean_t = sum(row["t"] for row in series) / n
    mean_m = sum(row["rss_mb"] for row in series) / n
    denominator = sum((row["t"] - mean_t) ** 2 for row in series)
    return sum((row["t"] - mean_t) * (row["rss_mb"] - mean_m) for row in series) / denominator * 60 if denominator else 0.0


def recommendations(data: dict[str, Any]) -> list[dict[str, str]]:
    """Plain-language advice, each with the number it rests on. The rules are about what the measurements show."""
    out: list[dict[str, str]] = []
    ramp, limits, cores = data["ramp"], data["limits"], data["environment"]["cpu_cores"]

    def add(severity: str, title: str, evidence: str, action: str) -> None:
        out.append({"severity": severity, "title": title, "evidence": evidence, "action": action})

    if not limits["reached_degradation"]:
        add("good", "No degradation in the tested range", f"interactive p95 stayed under {limits['slo']['p95_ms']:.0f} ms, heavy screens under {limits['slo']['heavy_p95_ms']:.0f} ms and errors under {limits['slo']['error_rate']:.0%} up to {ramp[-1]['users']} virtual users.",
            "Raise the top stage (--stages) to find the real limit before relying on this number.")
    else:
        add("warn", "Capacity limit found", f"Degradation starts at {limits['degradation_users']} virtual users (best sustainable: {limits['max_sustainable_users']} users, {limits['max_sustainable_rps']:.0f} req/s; peak {limits['peak_rps']:.0f} req/s at {limits['peak_rps_users']} users).",
            "Plan capacity with the sustainable figure, not the peak. Each virtual user here sends requests back-to-back, so one of them stands for many real people (see Method).")

    top = max(ramp, key=lambda stage: stage["users"]) if ramp else None
    # One process slowing down while the machine still has most of its cores idle: the process, not the hardware, is the limit.
    saturated = [stage for stage in ramp if degraded(stage, limits["slo"]) and stage["server"]["cpu_avg"] >= 100 and stage["server"]["machine_cpu_avg"] < 60 and data["environment"].get("server_processes", 1) <= 1]
    if saturated:
        first = saturated[0]
        add("high", "One server process cannot use the machine", f"From {first['users']} users the server used {first['server']['cpu_avg']:.0f}% of a core (about {first['server']['cpu_avg'] / 100:.1f} cores) while the whole machine was at {first['server']['machine_cpu_avg']:.0f}% of {cores} cores and responses slowed down.",
            "A Python process runs its Python code on one core at a time. Run several workers (uvicorn --workers N, or gunicorn with uvicorn workers), about one per core you can spare, behind the reverse proxy, and re-run this test to see the gain.")

    pool = [stage for stage in ramp if stage["errors"] and stage["error_latency_p50"] > 25000]
    if pool:
        add("high", "Probable database connection-pool exhaustion", f"At {pool[0]['users']} users failures arrive after about {pool[0]['error_latency_p50'] / 1000:.0f} s, the default wait for a free connection (a pool of 5, 10 extra).",
            "Make pool_size, max_overflow and pool_timeout settings, size them to the workers and to MySQL's max_connections, and fail fast (a short pool_timeout) so users see an error instead of a 30 s hang.")

    if top:
        median = top["light"]["p50"] or top["latency"]["p50"] or 1.0
        slow = sorted(((name, row) for name, row in top["endpoints"].items() if row["p95"] > max(3 * median, 200)), key=lambda item: -item[1]["p95"])[:4]
        if slow:
            add("medium", "A few endpoints dominate the slow responses", "; ".join(f"{name}: p95 {row['p95']:.0f} ms" for name, row in slow) + f" at {top['users']} users (overall median {median:.0f} ms).",
                "Look at each one's queries first (N+1 loads, missing indexes, work done in Python that SQL can do), then cache what changes rarely or compute it ahead of time.")
        heavy = sorted(((name, row) for name, row in top["endpoints"].items() if row["avg_kb"] > 100), key=lambda item: -item[1]["avg_kb"])[:3]
        if heavy:
            add("medium", "Large responses", "; ".join(f"{name}: {row['avg_kb']:.0f} KB per answer" for name, row in heavy) + ".",
                "Compress responses (GZip) and keep list pages small; every client waits for these bytes and the server spends CPU building them.")

    soak = data.get("soak")
    if soak and soak.get("memory_mb_per_min", 0) > 5 and soak["memory_growth_pct"] > 10:
        add("high", "Memory keeps growing under steady load", f"{soak['memory_mb_per_min']:.1f} MB per minute (+{soak['memory_growth_pct']:.0f}% over the soak).",
            "Run a longer soak and profile (tracemalloc): look for caches or lists that only grow, and recycle workers (--limit-max-requests) as a safety net.")
    elif soak and soak.get("memory_mb_per_min", 0) > 5:
        add("info", "Memory rose a little during the soak", f"{soak['memory_mb_per_min']:+.1f} MB per minute, {soak['memory_growth_pct']:+.1f}% from the start to the end of the soak: small next to the total, and it may be warming caches.",
            "Run the soak for an hour or more: growth that levels off is normal, growth that keeps going is a leak. Recycling workers (--limit-max-requests) caps the damage while you look.")
    elif soak:
        add("good", "Memory is stable under steady load", f"{soak['memory_mb_per_min']:+.1f} MB per minute over the soak.", "Repeat the soak for hours before a release.")

    spike = data.get("spike")
    if spike and not spike["recovered"]:
        add("high", "The server did not recover after the spike", f"p95 {spike['probe_p95']:.0f} ms one probe after the spike against {spike['baseline_p95']:.0f} ms before it.",
            "Find what stays stuck after the burst (queued work, exhausted pool, threads) and add load shedding (a limit on concurrent requests).")
    elif spike:
        add("good", "Recovered after the spike", f"p95 back to {spike['probe_p95']:.0f} ms (baseline {spike['baseline_p95']:.0f} ms) after {spike['users']} users arrived at once.", "Keep the spike stage in every release check.")

    login = None
    for stage in ramp:  # the lightest stage that has a fair number of sign-ins: it shows the cost of one, not of a queue
        row = stage["endpoints"].get("POST /auth/login")
        if row and row["count"] >= 3:
            login = (stage, row)
            break
    if login and login[1]["p50"] > 150:
        add("info", "Sign-in is slow by design", f"POST /auth/login p50 {login[1]['p50']:.0f} ms at {login[0]['users']} users: each one hashes the password (bcrypt), which is CPU work on purpose.",
            "Fine for people signing in once; do not lower the hash cost. A morning rush of sign-ins is the case to watch (more workers help).")

    rps = [stage["rps"] for stage in ramp]
    if len(rps) >= 3 and ramp[-1]["users"] >= 4 * limits["peak_rps_users"] and rps[-1] <= max(rps) * 1.05 and limits["peak_rps_users"] < ramp[-1]["users"]:
        add("medium", "Throughput stops growing long before the highest stage", f"Peak {max(rps):.0f} req/s at {limits['peak_rps_users']} users; at {ramp[-1]['users']} users {rps[-1]:.0f} req/s.",
            "Extra users only add waiting time past this point: the limit is a shared resource (CPU, threads, connections), not the number of clients.")
    errors = [stage for stage in ramp if stage["errors"]]
    if errors:
        kinds: dict[str, int] = {}
        for stage in errors:
            for kind, count in stage["error_kinds"].items():
                kinds[kind] = kinds.get(kind, 0) + count
        shed = kinds.get("HTTP 503", 0)
        others = sum(count for kind, count in kinds.items() if kind != "HTTP 503")
        add("info" if shed and not others else "medium", "Errors under load", ", ".join(f"{kind} x{count}" for kind, count in sorted(kinds.items(), key=lambda item: -item[1])[:5]) + ".",
            ("HTTP 503 is the server refusing work on purpose once it is full (MAX_CONCURRENT_REQUESTS), which keeps it healthy for everybody already inside. " if shed else "")
            + ("Timeouts and connection errors mean the server stopped accepting or answering; other HTTP 5xx means the code or the database failed. Check the server log for the matching stage." if others or not shed else "Raise capacity (workers) rather than the limit."))
    return out

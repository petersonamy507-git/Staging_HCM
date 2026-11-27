"""Stress test of the InovioHCM API: ramps virtual users up until the server degrades and breaks, then a spike and a steady soak, while it samples the server's CPU and memory.

Safe by construction: it talks only to this computer (127.0.0.1 / localhost) unless --allow-remote, and --mint-tokens / --login-users work only on a SQLite copy of the data (never MySQL).
Run it against `sandbox-api` (see docs/19-stress-testing.md), never against the live server or the real database.

    cd backend
    $env:DATABASE_URL = "sqlite+pysqlite:///D:/path/to/sandbox.db"      # the same copy the server under test uses
    .\\.venv\\Scripts\\python.exe scripts\\stress\\stress_test.py --base-url http://127.0.0.1:8001 --mint-tokens
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
import psutil

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(BACKEND))  # the application's own modules (tokens, the database session) for the sandbox helpers

import report  # noqa: E402
import stats  # noqa: E402
from loadgen import API, Credentials, ServerMonitor, default_mix, run_stage  # noqa: E402

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8001", help="the server under test (default: the sandbox API)")
    parser.add_argument("--allow-remote", action="store_true", help="allow a target that is not this computer (only for a staging server you own)")
    parser.add_argument("--stages", default="1,5,10,25,50,100,200", help="virtual users of each ramp stage, ascending")
    parser.add_argument("--stage-seconds", type=float, default=15)
    parser.add_argument("--think", type=float, default=0.0, help="seconds a virtual user waits between calls (0 = back to back, the harshest)")
    parser.add_argument("--spike-users", type=int, default=300, help="0 skips the spike")
    parser.add_argument("--spike-seconds", type=float, default=15)
    parser.add_argument("--soak-users", type=int, default=25, help="0 skips the soak")
    parser.add_argument("--soak-seconds", type=float, default=60)
    parser.add_argument("--timeout", type=float, default=30, help="seconds before a call counts as a timeout")
    parser.add_argument("--mint-tokens", action="store_true", help="sign in without passwords: make tokens for an administrator and for real employee logins from the SQLite copy named by DATABASE_URL")
    parser.add_argument("--admin-email", default="admin@sandbox.localhost")
    parser.add_argument("--employee-logins", type=int, default=40, help="how many employee logins to spread the load over")
    parser.add_argument("--login-users", type=int, default=0, help="create this many throw-away logins (SQLite copy only) for the sign-in scenario")
    parser.add_argument("--admin-token", default="", help="instead of --mint-tokens: an administrator's token")
    parser.add_argument("--out", default="", help="report folder (default backend/stress_reports/<time>)")
    parser.add_argument("--title", default="InovioHCM stress test report")
    parser.add_argument("--db-label", default="", help="what database the server uses, for the report (default: from DATABASE_URL)")
    return parser.parse_args(argv)


def check_target(args: argparse.Namespace) -> int:
    parsed = urlparse(args.base_url)
    if parsed.hostname not in LOCAL_HOSTS and not args.allow_remote:
        sys.exit(f"Refusing to load {parsed.hostname}: the stress test only targets this computer. Use --allow-remote for a staging server you own (never production).")
    return parsed.port or (443 if parsed.scheme == "https" else 80)


def sandbox_session():
    """A session on the SQLite copy named by DATABASE_URL; refuses anything else (a stress test must never write to the real MySQL)."""
    sys.path.insert(0, str(BACKEND))
    from app.core.config import get_settings
    from app.db.session import open_session

    if not get_settings().sqlalchemy_url.startswith("sqlite"):
        sys.exit("Refusing: --mint-tokens and --login-users work only on a SQLite copy of the data. Set DATABASE_URL=sqlite+pysqlite:///<path to the sandbox copy>.")
    return open_session()


def credentials(args: argparse.Namespace) -> Credentials:
    creds = Credentials(admin_token=args.admin_token)
    if not (args.mint_tokens or args.login_users):
        return creds
    from app.core.security import hash_password, login_token
    from app.models import User
    from sqlalchemy import select

    db = sandbox_session()
    if args.mint_tokens:
        admin = db.scalar(select(User).where(User.email == args.admin_email)) or db.scalar(select(User).where(User.role == "super_admin", User.is_active.is_(True)))
        if not admin:
            sys.exit("No administrator login found in the sandbox copy (use --admin-email).")
        creds.admin_token = login_token(admin, True)
        for user in db.scalars(select(User).where(User.role == "employee", User.is_active.is_(True), User.employee_id.is_not(None)).limit(args.employee_logins)):
            creds.user_tokens.append(login_token(user, True))
    for number in range(args.login_users):
        email, password = f"stress.{number:03d}@stress.invalid", secrets.token_urlsafe(12)
        user = db.scalar(select(User).where(User.email == email))
        if not user:
            user = User(email=email, full_name=f"Stress User {number:03d}", role="employee", password_hash="", is_active=True)
            db.add(user)
        user.password_hash = hash_password(password)
        creds.logins.append({"email": email, "password": password})
    db.commit()
    db.close()
    return creds


def preflight(base_url: str, mix, creds: Credentials) -> tuple[list, list[dict]]:
    """One call of each scenario; the ones that do not answer 2xx/3xx (a missing route, a role problem) are left out and listed."""
    kept, seen = [], []
    with httpx.Client(base_url=base_url, timeout=60) as client:
        try:
            client.get("/health").raise_for_status()
        except httpx.HTTPError as failure:
            sys.exit(f"The server at {base_url} does not answer /health: {failure}")
        for scenario in mix:
            headers, body = {}, scenario.body
            if scenario.role == "admin":
                headers["Authorization"] = f"Bearer {creds.admin_token}"
            elif scenario.role == "any":
                headers["Authorization"] = f"Bearer {(creds.user_tokens or [creds.admin_token])[0]}"
            elif scenario.role == "anon":
                if not creds.logins:
                    seen.append({"name": scenario.name, "status": "skipped", "note": "no login users (--login-users)"})
                    continue
                body = creds.logins[0]
            begun = time.perf_counter()
            answer = client.request(scenario.method, API + scenario.path, headers=headers, json=body)
            took = (time.perf_counter() - begun) * 1000
            good = answer.status_code < 400
            seen.append({"name": scenario.name, "status": answer.status_code, "ms": round(took), "note": "" if good else "left out"})
            if good:
                kept.append(scenario)
    return kept, seen


def config_review(monitor: ServerMonitor) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    try:
        sys.path.insert(0, str(BACKEND))
        from app.db.session import build_engine

        pool = build_engine("mysql+pymysql://user:pw@127.0.0.1/db").pool
        rows.append({"setting": "Database connections per server process (MySQL)", "value": f"{pool.size()} + {pool._max_overflow} extra, wait {pool._timeout:.0f} s",
                     "effect": "No more than this many requests can use the database at once per process; the rest wait, then fail after the wait."})
    except Exception:  # noqa: BLE001 - a review line that cannot be read is left out
        pass
    try:
        import anyio

        async def limit() -> int:
            return int(anyio.to_thread.current_default_thread_limiter().total_tokens)

        rows.append({"setting": "Threads for ordinary (sync) endpoints", "value": str(asyncio.run(limit())), "effect": "Every endpoint declared with def runs in this pool: that many at once, per server process."})
    except Exception:  # noqa: BLE001
        pass
    try:
        if not os.environ.get("DATABASE_URL", "").startswith("sqlite"):
            raise RuntimeError("the application is imported only against a SQLite copy (importing it elsewhere would start the device reader)")
        from app.main import app as application

        names = [m.cls.__name__ for m in application.user_middleware]
        rows.append({"setting": "Response compression (GZip)", "value": "on" if "GZipMiddleware" in names else "off", "effect": "Large JSON answers (the employee list is ~177 KB a page) are sent uncompressed when off."})
    except Exception:  # noqa: BLE001
        pass
    rows.append({"setting": "Server processes under test", "value": str(monitor.processes()), "effect": "A Python process uses one core for Python code; capacity scales with workers."})
    rows.append({"setting": "Password hashing (bcrypt cost)", "value": "12 (default)", "effect": "Each sign-in costs about a quarter of a second of one core, on purpose."})
    return rows


METHOD = [
    "Virtual users are asyncio tasks that send a weighted mix of the application's real calls back to back (no thinking time unless --think is set), so one virtual user stands for many real people: a person sends a call every few seconds, this user sends one the moment the last answer arrives.",
    "A stage's requests per second counts only successful answers (status under 400). Response times are of successful answers; errors are counted separately.",
    "Interactive calls (lists, dashboard, notifications) are judged by p95 under 1 s; heavy screens (reports, payroll preview, the attendance dashboard, sign-in) by p95 under 5 s. Degraded means either limit missed or errors over 1%; broken means errors or p95 over the second limits, or throughput falling under half of the best earlier stage. The limits are printed with the report and can be changed in stats.SLO.",
    "The server process and its children are sampled twice a second (CPU as a percent of one core, resident memory). The load generator runs on the same computer, so its own CPU is shown: when the machine is not saturated the server, not the generator, was the limit.",
    "The run used a SQLite copy of the data on one computer. SQLite and MySQL behave differently under concurrent writes and over a network; use these numbers to compare changes and to find bottlenecks in the application code, and repeat the run against a staging copy on MySQL before sizing production.",
    "Only read calls and a payroll preview (which rolls back) are sent, so the data does not change. The sign-in scenario uses throw-away logins created in the copy.",
]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    port = check_target(args)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = Path(args.out) if args.out else BACKEND / "stress_reports" / stamp
    out.mkdir(parents=True, exist_ok=True)
    creds = credentials(args)
    if not creds.admin_token:
        sys.exit("No token: use --mint-tokens (SQLite sandbox copy) or --admin-token.")
    mix, seen = preflight(args.base_url, default_mix(), creds)
    print("Preflight:", ", ".join(f"{row['name']} {row['status']}" for row in seen))
    heavy = frozenset(scenario.name for scenario in mix if scenario.heavy)
    monitor = ServerMonitor(port)
    if monitor.pid is None:
        print(f"Warning: nothing listens on port {port} on this computer, so CPU and memory are not sampled.")
    monitor.start()
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    bands: list[tuple[float, float, str]] = []

    def stage(phase: str, label: str, users: int, seconds: float) -> dict:
        monitor.label = label
        begin = monitor.now()
        samples, elapsed = asyncio.run(run_stage(args.base_url, users, seconds, mix, creds, args.think, args.timeout))
        end = monitor.now()
        bands.append((begin, end, label))
        result = stats.summarize_stage(label, phase, users, elapsed, samples, monitor.window(begin, end), heavy)
        print(f"[{phase}] {label}: {result['requests']} calls, {result['rps']:.0f} req/s, p50 {result['latency']['p50']:.0f} ms, p95 {result['light']['p95']:.0f} ms (heavy {result['heavy']['p95']:.0f}), "
              f"errors {result['error_rate'] * 100:.1f}%, server CPU {result['server']['cpu_avg']:.0f}%, {result['server']['rss_max']:.0f} MB", flush=True)
        return result

    stage("warm-up", "warm-up", 3, 4)
    ramp: list[dict] = []
    for users in [int(item) for item in args.stages.split(",")]:
        ramp.append(stage("ramp", f"{users} users", users, args.stage_seconds))
        if len(ramp) >= 2 and ramp[-1]["error_rate"] > 0.5 and ramp[-2]["error_rate"] > 0.5:
            print("The server is failing most calls: the ramp stops here.")
            break

    data: dict = {"title": args.title, "target": args.base_url, "started_at": started_at, "ramp": ramp}
    if args.spike_users:
        before = stage("probe", "before the spike", 3, 6)
        spike = stage("spike", f"spike {args.spike_users}", args.spike_users, args.spike_seconds)
        time.sleep(3)
        after = stage("probe", "after the spike", 3, 8)
        recovered = after["light"]["p95"] <= max(2 * before["light"]["p95"], stats.SLO["p95_ms"]) and after["error_rate"] <= stats.SLO["error_rate"]
        data["spike"] = {"users": args.spike_users, "stage": spike, "baseline_p95": before["light"]["p95"], "probe_p95": after["light"]["p95"], "recovered": recovered,
                         "summary_text": (f"{args.spike_users} users arrived at once for {args.spike_seconds:.0f} s: {spike['rps']:.0f} req/s, interactive p95 {spike['light']['p95']:.0f} ms, errors {spike['error_rate'] * 100:.1f}%. "
                                          f"Afterwards interactive p95 was {after['light']['p95']:.0f} ms against {before['light']['p95']:.0f} ms before: the server {'recovered' if recovered else 'did NOT recover'}.")}
    if args.soak_users:
        begin = monitor.now()
        soak = stage("soak", f"soak {args.soak_users}", args.soak_users, args.soak_seconds)
        series = monitor.window(begin, monitor.now())
        slope = stats.memory_slope_mb_per_min(series)
        cut = max(len(series) // 5, 1)
        first = sum(row["rss_mb"] for row in series[:cut]) / cut if series else 0.0
        last = sum(row["rss_mb"] for row in series[-cut:]) / cut if series else 0.0
        data["soak"] = {"users": args.soak_users, "stage": soak, "memory_mb_per_min": slope, "memory_growth_pct": (last - first) / first * 100 if first else 0.0,
                        "summary_text": (f"{args.soak_users} users for {args.soak_seconds:.0f} s: {soak['requests']} calls, {soak['rps']:.0f} req/s, interactive p95 {soak['light']['p95']:.0f} ms, errors {soak['error_rate'] * 100:.2f}%; "
                                         f"server memory {first:.0f} MB to {last:.0f} MB ({slope:+.1f} MB/min).")}
    monitor.stop()
    data["timeline"] = monitor.rows
    data["bands"] = bands
    data["limits"] = stats.find_limits(ramp)
    data["environment"] = {"cpu_cores": psutil.cpu_count(), "memory_gb": psutil.virtual_memory().total / 2**30, "python": platform.python_version(), "os": f"{platform.system()} {platform.release()}",
                           "server_pid": monitor.pid, "server_processes": monitor.processes(), "database": args.db_label or (os.environ.get("DATABASE_URL", "unknown").split(":")[0])}
    data["config"] = {"stages": args.stages, "stage_seconds": args.stage_seconds, "think": args.think, "mix": [{"name": s.name, "weight": s.weight, "role": s.role} for s in mix], "preflight": seen}
    data["config_review"] = config_review(monitor)
    data["recommendations"] = stats.recommendations(data)
    data["method"] = METHOD
    (out / "results.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    (out / "report.html").write_text(report.build_html(data), encoding="utf-8")
    (out / "report.md").write_text(report.build_markdown(data), encoding="utf-8")
    print(f"\nReport: {out / 'report.html'}")
    print(report._verdict(data)[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

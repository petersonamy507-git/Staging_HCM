"""The load: virtual users that send a weighted mix of the application's real calls, one after the other, over keep-alive connections; plus a sampler of the server's CPU and memory."""

from __future__ import annotations

import asyncio
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
import psutil

from stats import Sample

API = "/api/v1"  # the scenarios' paths are relative to it


@dataclass(frozen=True)
class Scenario:
    name: str  # also the key in the report: "GET /employees (50)"
    method: str
    path: str
    weight: int
    role: str = "any"  # "admin" needs the administrator's token, "any" uses an ordinary login's, "anon" sends none
    body: dict[str, Any] | None = None
    heavy: bool = False  # a report, a payroll run or sign-in: judged by the looser limit


def default_mix() -> list[Scenario]:
    """What people do all day (open the dashboard, read notifications, look at lists), a few heavy screens, and a trickle of sign-ins."""
    return [
        Scenario("GET /auth/me", "GET", "/auth/me", 10),
        Scenario("GET /dashboard/ess", "GET", "/dashboard/ess", 14),
        Scenario("GET /notifications", "GET", "/notifications?limit=30", 14),
        Scenario("GET /announcements", "GET", "/announcements", 6, "admin"),
        Scenario("GET /employees (50)", "GET", "/employees?page=1&size=50", 12, "admin"),
        Scenario("GET /employees (200)", "GET", "/employees?page=1&size=200", 5, "admin"),
        Scenario("GET /payroll/payslips", "GET", "/payroll/payslips?year=2026&month=10&size=50", 8, "admin"),
        Scenario("GET /dashboard/attendance", "GET", "/dashboard/attendance", 6, "admin", heavy=True),
        Scenario("GET /reports/payrollsummary", "GET", "/reports/payrollsummary?month=October&year=2026", 5, "admin", heavy=True),
        Scenario("POST /payroll/preview", "POST", "/payroll/preview?employee_group=Synexio%20Technologies", 2, "admin", {"year": 2026, "month": 11}, heavy=True),
        Scenario("GET /payroll/my-payslips", "GET", "/payroll/my-payslips", 6),
        Scenario("POST /auth/login", "POST", "/auth/login", 4, "anon", heavy=True),
    ]


@dataclass
class Credentials:
    admin_token: str = ""
    user_tokens: list[str] = field(default_factory=list)
    logins: list[dict[str, str]] = field(default_factory=list)  # [{"email", "password"}] for the sign-in scenario


async def run_stage(base_url: str, users: int, seconds: float, mix: list[Scenario], creds: Credentials, think: float = 0.0, timeout: float = 30.0, seed: int = 1) -> tuple[list[Sample], float]:
    """`users` virtual users for `seconds`. Returns every sample and the real elapsed time (a stage ends when its last request has been answered)."""
    limits = httpx.Limits(max_connections=users + 10, max_keepalive_connections=users + 10)
    samples: list[Sample] = []
    weights = [scenario.weight for scenario in mix]
    started = time.perf_counter()
    deadline = started + seconds

    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=httpx.Timeout(timeout)) as client:
        async def user(index: int) -> None:
            rng = random.Random(seed * 100003 + index)
            own = creds.user_tokens[index % len(creds.user_tokens)] if creds.user_tokens else creds.admin_token
            while time.perf_counter() < deadline:
                scenario = rng.choices(mix, weights)[0]
                headers: dict[str, str] = {}
                body = scenario.body
                if scenario.role == "admin":
                    headers["Authorization"] = f"Bearer {creds.admin_token}"
                elif scenario.role == "any":
                    headers["Authorization"] = f"Bearer {own}"
                elif scenario.role == "anon" and creds.logins:
                    body = {"email": (login := rng.choice(creds.logins))["email"], "password": login["password"]}
                begun = time.perf_counter()
                status, error, size = 0, "", 0
                try:
                    answer = await client.request(scenario.method, API + scenario.path, headers=headers, json=body)
                    status, size = answer.status_code, len(answer.content)
                    if status >= 500:
                        error = f"HTTP {status}"
                except httpx.TimeoutException:
                    error = "timeout"
                except httpx.HTTPError as failure:
                    error = type(failure).__name__
                samples.append(Sample(scenario.name, (time.perf_counter() - begun) * 1000, status, error, size))
                if think:
                    await asyncio.sleep(think * rng.uniform(0.5, 1.5))

        await asyncio.gather(*(user(i) for i in range(users)))
    return samples, time.perf_counter() - started


class ServerMonitor:
    """Samples the server process tree (the listener on `port` and its children: uvicorn workers) twice a second: CPU (percent of one core), memory, threads, plus the whole
    machine's CPU and this load generator's own CPU, so a result can say whether the generator or the server was the limit."""

    def __init__(self, port: int, interval: float = 0.5) -> None:
        self.port, self.interval = port, interval
        self.rows: list[dict[str, Any]] = []
        self.pid = self._find_pid()
        self.label = ""
        self.t0 = time.perf_counter()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._procs: dict[int, psutil.Process] = {}

    def _find_pid(self) -> int | None:
        for conn in psutil.net_connections(kind="tcp"):
            if conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port == self.port and conn.pid:
                return conn.pid
        return None

    def start(self) -> None:
        psutil.cpu_percent(None)
        self.generator = psutil.Process()
        self.generator.cpu_percent(None)
        self.t0 = time.perf_counter()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3)

    def processes(self) -> int:
        return len(self._procs)

    def _tree(self) -> list[psutil.Process]:
        if self.pid is None:
            return []
        try:
            root = psutil.Process(self.pid)
            live = [root, *root.children(recursive=True)]
        except psutil.Error:
            return []
        for proc in live:
            self._procs.setdefault(proc.pid, proc)  # the same object keeps its previous reading, which cpu_percent needs
        return [self._procs[proc.pid] for proc in live]

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            cpu = rss = threads = 0.0
            for proc in self._tree():
                try:
                    cpu += proc.cpu_percent(None)
                    rss += proc.memory_info().rss
                    threads += proc.num_threads()
                except psutil.Error:
                    continue
            self.rows.append({"t": time.perf_counter() - self.t0, "cpu": cpu, "rss_mb": rss / 2**20, "threads": threads, "machine_cpu": psutil.cpu_percent(None),
                              "generator_cpu": self.generator.cpu_percent(None), "label": self.label})

    def window(self, start: float, end: float) -> list[dict[str, Any]]:
        return [row for row in self.rows if start <= row["t"] <= end]

    def now(self) -> float:
        return time.perf_counter() - self.t0

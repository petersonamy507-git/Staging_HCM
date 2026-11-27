"""Capacity guards found by the stress test (docs/19-stress-testing.md): a busy server says so at once instead of queueing without limit, the database session never needs a
worker thread to be given back, and the connection pool is sized (and bounded) from settings."""

import asyncio
import inspect

import httpx

from app.db import session as db_session
from app.main import ConcurrencyLimit


def test_a_busy_server_refuses_at_once_and_exempt_paths_always_pass():
    release = asyncio.Event()

    async def slow_app(scope, receive, send):
        if scope["path"] != "/health":
            await release.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def scenario():
        limited = ConcurrencyLimit(slow_app, 2, ("/health",))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=limited), base_url="http://test") as client:
            first, second = asyncio.create_task(client.get("/work")), asyncio.create_task(client.get("/work"))
            await asyncio.sleep(0.05)  # both are inside and waiting
            refused = await client.get("/work")  # the third finds the server full
            health = await client.get("/health")  # a monitor can still tell busy from dead
            release.set()
            done = [await first, await second]
            later = await client.get("/work")  # the count went back down
            return refused, health, done, later, limited.active

    refused, health, done, later, active = asyncio.run(scenario())
    assert refused.status_code == 503 and refused.headers["retry-after"] == "2" and "busy" in refused.json()["detail"]
    assert health.status_code == 200 and [r.status_code for r in done] == [200, 200] and later.status_code == 200 and active == 0


def test_the_limit_can_be_turned_off():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=ConcurrencyLimit(app, 0, ())), base_url="http://test") as client:
            return [(await client.get("/x")).status_code for _ in range(5)]

    assert asyncio.run(scenario()) == [200] * 5


def test_the_database_session_is_given_back_without_a_worker_thread():
    assert inspect.isasyncgenfunction(db_session.get_db)  # an async dependency is entered and left on the event loop, so a full thread pool cannot hold connections hostage


def test_the_pool_comes_from_settings_for_file_and_server_databases():
    from app.core.config import get_settings

    settings = get_settings()
    for url in ("sqlite+pysqlite:///capacity-test-never-opened.db", "mysql+pymysql://user:pw@127.0.0.1/db"):
        pool = db_session.build_engine(url).pool
        assert (pool.size(), pool._max_overflow, pool._timeout) == (settings.db_pool_size, settings.db_max_overflow, settings.db_pool_timeout), url
    assert settings.db_pool_size + settings.db_max_overflow >= 40  # at least as many connections as the 40 worker threads that can use them


def test_only_calls_that_get_a_log_line_cost_a_thread(client, auth):
    from app.services import system_log
    from starlette.requests import Request

    def request(method, path, token=True):
        headers = [(b"authorization", b"Bearer x")] if token else []
        return Request({"type": "http", "method": method, "path": path, "headers": headers, "query_string": b""})

    assert system_log.wants_line(request("POST", "/api/v1/employees"), 201) is True
    assert system_log.wants_line(request("GET", "/api/v1/employees"), 200) is False  # a list loading writes nothing
    assert system_log.wants_line(request("POST", "/api/v1/employees"), 500) is False and system_log.wants_line(request("POST", "/api/v1/employees", token=False), 201) is False


def test_a_payroll_run_reads_shared_lists_once_not_once_per_person(client, auth, db, people):
    """The preview used to run about 31 statements per employee (every bonus, loan and recurring list re-read for each one); the lists are now read once per run."""
    from sqlalchemy import event

    from app.models import Employee
    from tests.test_payroll import approve, configure, salary

    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    extra = [Employee(code=f"X-{i}", name=f"Extra {i}") for i in range(10)]
    db.add_all(extra)
    db.commit()
    everybody = [people["staff"], *extra]
    for employee in everybody:
        salary(client, hr, employee.id, gross="30000")
    approve(client, hr, "bonus", people["staff"].id, {"Title": "B", "Date": "2026-03-10", "BonusType": "Fixed Amount", "Amount": "1000", "IsTaxable": "No"})
    statements = []

    @event.listens_for(db_session.get_engine(), "before_cursor_execute")
    def count(*_args):
        statements.append(1)

    def preview(ids):
        statements.clear()
        body = client.post("/api/v1/payroll/preview", json={"year": 2026, "month": 3, "employee_ids": ids}, headers=hr).json()
        return len(statements), body["payslips"]

    one, rows_one = preview([people["staff"].id])
    many, rows_many = preview([employee.id for employee in everybody])
    event.remove(db_session.get_engine(), "before_cursor_execute", count)
    assert len(rows_one) == 1 and len(rows_many) == 11
    assert (many - one) / 10 < 12, f"{(many - one) / 10:.0f} extra statements per person"
    assert any(label.startswith("Bonus") for label, _ in rows_many[0]["others"]) or any(label.startswith("Bonus") for row in rows_many for label, _ in row["others"])  # the shared list still reaches the right person


def test_parse_day_answers_exactly_as_before_but_remembers_its_answers():
    from datetime import date, datetime

    from app.services import leave

    def reference(value):
        for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d/%b/%Y", "%d-%m-%Y", "%d-%b-%y", "%d/%m/%Y", "%d %B %Y", "%d %b %Y", "%d-%B-%Y"):
            try:
                return datetime.strptime((value or "").strip(), fmt).date()
            except ValueError:
                continue
        return None

    samples = ["2026-03-05", "2026-3-5", " 2026-03-05 ", "05-Mar-2026", "05/Mar/2026", "05-03-2026", "05-Mar-26", "05/03/2026", "5 March 2026", "5 Mar 2026", "05-March-2026",
               "2026-02-30", "0000-00-00", "2026-13-01", "", None, "garbage", "2026/03/05", "٢٠٢٦-٠٣-٠٥"]
    for text in samples:
        assert leave.parse_day(text) == reference(text), text
    assert leave.parse_day("2026-03-05") == date(2026, 3, 5)
    before = leave._parse_day.cache_info().hits
    leave.parse_day("2026-03-05")
    assert leave._parse_day.cache_info().hits == before + 1

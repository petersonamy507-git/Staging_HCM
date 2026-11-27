# 19. Stress testing

Read this when: you want to know how many people the system serves at once, before a release, after a change that touches queries or payroll, or when the server "hangs".
Skip it when: you are looking for correctness tests (see [10-testing.md](10-testing.md)); this is about speed, capacity and stability.

## What it is
`backend/scripts/stress/` is a stress-test tool. It sends a mix of the application's real calls from many virtual users, raises the number of users stage by stage until the server slows down and then fails, fires a sudden spike, holds a steady load (soak), and samples the server's CPU and memory the whole time. It ends with a report: one self-contained HTML page with charts (no libraries, works offline, follows light and dark mode), a Markdown summary, and `results.json`.

| File | Job |
| --- | --- |
| `stress_test.py` | the runner (command line): preflight, ramp, spike, soak, report |
| `loadgen.py` | the virtual users (asyncio + httpx) and the sampler of the server process (psutil) |
| `stats.py` | percentiles, the limits, the degradation and breaking points, the recommendations (pure functions) |
| `charts.py`, `report.py` | SVG charts and the HTML / Markdown report |
| `compare.py` | several runs on the same charts (before / after, 1 worker / 4 workers) |
| `rebuild.py` | rebuild a report from its `results.json` after changing limits or wording |

Tests of the tool itself: `backend/tests/test_stress_tools.py`. Needs `psutil` (`backend/requirements-stress.txt`); the application does not.

## Run it (safely)
Never against the live server or the real database. It refuses a target that is not this computer (`--allow-remote` is only for a staging server you own), and `--mint-tokens` / `--login-users` refuse anything but a **SQLite copy** of the data. Only reads and a payroll preview (which rolls back) are sent; the sign-in scenario uses throw-away logins (`stress.NNN@stress.invalid`) created in the copy.

1. Have a SQLite copy of the data and start the API on it (for example port 8001; `sandbox-api` in `.claude/launch.json` does this), the same way as the live one: one worker, or `--workers 4` to compare. The copy for the first runs was made by creating the tables on a SQLite engine (`Base.metadata.create_all`) and copying the rows of the live database into it; it holds real employee data, so keep it out of git and off shared drives. A script that builds a synthetic copy (so anyone can run the test without real data) is not written yet; see "Still to do" below.
2. In another PowerShell window, from `D:\flowhcm\backend`:
```powershell
$env:DATABASE_URL = "sqlite+pysqlite:///D:/path/copy.db"      # the same copy the server uses
.\.venv\Scripts\python.exe scripts\stress\stress_test.py --base-url http://127.0.0.1:8001 --mint-tokens --login-users 20
```
Defaults: stages 1, 5, 10, 25, 50, 100, 200 virtual users of 15 s each, a 300-user spike, a 25-user soak of 60 s, no thinking time. Useful options: `--stages 1,10,50,200,400`, `--stage-seconds 30`, `--soak-seconds 600`, `--think 1` (closer to real people), `--spike-users 0`, `--out folder`. The report is written to `backend/stress_reports/<time>/` (ignored by git); `report.html` is the one to open. A full default run takes about four minutes. To compare runs: `scripts\stress\compare.py run-a\results.json run-b\results.json --names "before,after" --out comparison.html`.

## What is measured, and what "too slow" means
- Per stage: requests per second (successful only), p50 / p95 / p99 / max response time, errors by kind, server CPU (percent of one core, summed over the server's processes), memory, and the machine's and the generator's own CPU (so a result can say whether the server or the generator was the limit).
- Interactive calls (lists, dashboard, notifications) must keep **p95 under 1 s**; heavy screens (reports, payroll preview, the attendance dashboard, sign-in) **under 5 s**; errors **under 1%**. A stage that misses these is *degraded*; errors over 5%, interactive p95 over 5 s, heavy p95 over 15 s or throughput falling under half the best earlier stage is *broken*. The limits are `stats.SLO`.
- The report states the best stage that met the limits (use that, not the peak, for capacity planning), where it degrades and where it breaks, whether the server recovered after the spike, and memory growth in the soak, then gives recommendations with the number each rests on.
- One virtual user sends calls back to back; a real person sends one every few seconds, so a virtual user stands for many people. Judge by trend and by before/after, not by the absolute user count.

## First results (3 Nov 2026) and what was fixed
Machine: Windows 11, 20 logical cores, 32 GB; the server on a SQLite copy of the live data (745 active employees, 700+ payslips a month), one uvicorn worker unless stated. Reports: `docs/stress-reports/2026-11-03/` (`comparison.html` first).

| Run | Peak req/s | Best stage within the limits | Degrades at | Breaks at | After the spike |
| --- | --- | --- | --- | --- | --- |
| Before the fixes, 1 worker | 13 | 5 users | 10 | 50 | **never answered again** |
| After the fixes, 1 worker | 21 | 5 users | 10 | 50 | recovered at once (p95 295 ms) |
| After the fixes, 4 workers | 35 | 10 users (31 req/s) | 25 | 100 | recovered at once (p95 226 ms) |

**Finding 1, a hang that never ends (fixed).** Above about 50 virtual users the server stopped answering everything, `/health` included, with near-zero CPU, and did not recover after the load stopped. Cause: ordinary (`def`) endpoints run in 40 worker threads, and the database session dependency `get_db` was a sync generator, which also needs a worker thread to give its connection back. With the pool at 5 + 10 connections, every thread ended up waiting for a connection that a finished request could only return by getting a thread. Fixes: `get_db` is `async` (it is entered and left on the event loop); the pool is sized from settings (`DB_POOL_SIZE` 25, `DB_MAX_OVERFLOW` 25, `DB_POOL_TIMEOUT` 10 s, so a pile-up fails fast instead of hanging 30 s); a limit of `MAX_CONCURRENT_REQUESTS` (80) requests in flight, beyond which the server answers `503 busy` at once (`/health` and the devices' push exempt); and the System Logs line no longer takes a worker thread for calls that write none (`system_log.wants_line`). Tests: `tests/test_capacity.py`.

**Finding 2, the payroll preview did 31 queries per employee (fixed).** 1,687 SQL statements for 54 people: every bonus, loan and recurring list was re-read in full for every employee, and attendance was worked out one person at a time. Now each list is read once per run (a cache kept on the session and dropped the moment the session writes, commits or rolls back) and attendance is computed for the whole cycle in one pass (`payroll.prefetch_attendance`). Same payslips, 1,414 ms to 119 ms and 255 statements. Test: the statements added per extra person stay under 12.

**Finding 3, 90% of the attendance dashboard was date parsing (fixed).** `leave.parse_day` tried up to nine `strptime` formats for every date (51,440 calls for 6,602 dates). It now answers ISO dates directly and remembers its answers (it is a pure function). Same results (the test compares it with the old code on awkward inputs); 951 ms to 152 ms.

Result of the three fixes on one worker: single-user throughput 6 to 20 requests a second, sustained load 13 req/s (was 5 to 10), the server survives the spike.

**Finding 4, one process does not use the machine (recommendation, measured).** With one worker the server used about 2.3 cores while the machine sat at 13 to 25% busy. Four workers gave 2.4 times the sustained throughput (31 against 13 req/s), no errors up to 200 users and interactive p95 at 25 users of 1.6 s against 4.4 s. Run several workers in production.

## Still slow, and what to do (from the reports)
- **Heavy screens still take seconds under load**: `POST /payroll/preview` (p95 27 s at 400 users), `GET /payroll/payslips` (loads every payslip of the month with its JSON lines, then slices a page in Python: page in SQL), `GET /dashboard/ess` (32 statements), `GET /reports/payrollsummary` (168 KB). Profile each with `cProfile` the way the three fixes were found (statement counts per table are the quickest guide).
- **Large answers**: employee list pages of 130 to 180 KB, reports of 170 to 250 KB. Compress at the reverse proxy (nginx `gzip on`); do not add GZip to the application, the proxy does it without taking a Python core.
- **SQLite is not MySQL.** These runs used SQLite on one disk, where every writer (System Logs lines, a sign-in, a payroll preview's temporary changes) blocks the others; InnoDB does not do that, so MySQL should scale better for mixed read and write load. Repeat the run on a staging copy on MySQL before sizing production, and keep `(DB_POOL_SIZE + DB_MAX_OVERFLOW) x workers` under MySQL's `max_connections` (151 by default).
- **Memory** rose about 11 MB a minute (one worker) and 31 MB a minute (four workers, 5 processes) during a 60 s soak, 2% of the total. Run an hour-long soak (`--soak-seconds 3600`) before going live; recycling workers (`--limit-max-requests`) caps any leak.
- **Sign-in costs about 330 ms of one core** on purpose (bcrypt). Many people signing in at 08:00 is the case to size for; more workers help.
- Re-run the tool after any change to queries, payroll, reports or the dashboard, and keep the new `comparison.html` next to the old ones.
- **Still to do**: a generator of a synthetic SQLite copy (employees, schedules, attendance, payslips of the same size as production) so the test can run on any machine without real data; a MySQL staging run; an hour-long soak; a run with `--think 1` to estimate real concurrent people.

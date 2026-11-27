# 10. Testing

Read this when: you change backend logic, add an endpoint, or want to know what a green run proves.
Skip it when: you only touch CSS or copy text.

## Strategy

1. **Backend behaviour tests with pytest** against an in-memory SQLite database (`backend/tests/conftest.py` sets `DATABASE_URL=sqlite+pysqlite:///:memory:` and a test `JWT_SECRET`). Each test gets a fresh schema (`Base.metadata.drop_all` then `create_all`). The FastAPI `TestClient` hits the real routers.
2. **Frontend type check** with `tsc --noEmit`. There are no frontend unit or end-to-end tests. `playwright` is installed only for the screenshot scripts in `scripts/`.
3. **Manual verification in the browser** after every UI change (the Claude desktop browser pane, signed in as the seed admin), and **checks against the real MySQL data** with small scripts for imports (counts, sample rows, comparisons with the workbooks).
4. **Schema drift**: `alembic check` against MySQL, because SQLite tests cannot see MySQL server defaults.

## How to run

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend -q            # full suite, about 5 minutes
.\backend\.venv\Scripts\python.exe -m pytest backend\tests\test_access.py -q
.\backend\.venv\Scripts\python.exe -m pytest backend -q -k "night_shift or entity"
npx tsc --noEmit
```

Last full run: 2026-10-28, **403 collected, 402 passed** (`tests/test_security.py`, 24 tests from the penetration test, is part of it: template hand-out, user-management escalation, token forging and revocation, IDOR, sensitive reports, injection fuzz, headers, zip bomb); the one failure, `test_dashboard.py::test_dashboards_use_the_last_loaded_day_when_nothing_newer_is_there`, depends on today's date (a holiday falls on its day) and is listed in [13-known-issues.md](13-known-issues.md). `tests/test_security_assessment.py` (27 tests) holds one block per finding of the external assessment report of 22 Nov 2026 (exit and payload rules, token version and the session cookie, HTML cleaner, sign-in limits, device key and addresses, CSV and upload checks, `/health`, seed password, SQL paging); the full-suite result of that pass is in [12-status.md](12-status.md). Add new tests to the file of the module you change.

## Fixtures (`backend/tests/conftest.py`)

- `db`: fresh session on the in-memory engine.
- `client`: `TestClient(app)`.
- `people`: two employees (`E-1` "Test Employee", `E-2` "Other Employee") and one user per role (`<role>@example.com`, password `Passw0rd!x`); the `employee` login is linked to `E-1`.
- `auth(role)`: logs in and returns the `Authorization` header.
- Helpers in `tests/test_attendance.py`: `add_shift(db, name, start, end)`, `schedule(client, headers, people, days)`.

## Test files and what they cover

| File | Tests | Covers |
| --- | --- | --- |
| test_access.py | 10 | Role templates to login roles, permission catalog, template CRUD, per-employee grants/revocations, hand-out limits, apply-to-login |
| test_attendance.py | 16 | Amend attendance statuses and flags, overrides, schedule copy/upload, close summary and penalties, repost, register upload, approved requests take effect, punch sanity |
| test_auth.py | 13 | Login, lockout, change password, password setup links, me |
| test_payslip_sheet.py | 7 | Employee Payslip Detail workbook: layout, amounts equal the payslip, setup names and narrows it, nothing to download, permissions, rejected left out, every Car Allowance line in one column, how an Allowance line is named |
| test_entity_rights.py | 9 | Entity Rights: the template's permissions, a limited login sees only its entities (employees, leave, requests, payroll lists, System Logs), cannot add or move an employee into another entity, hands out only its own entities |
| test_system_logs.py | 13 | System Logs: sign-in, failed sign-in (no password kept), sign-out, a change is a line and a refused one is not, views, filters, last login, permissions, a broken log or a missing table never breaks a request or a sign-in |
| test_chat.py | 45 | HR Assistant: own data only, allowlist, forged ids, privileged logins, navigation targets, flows over several turns, confirmation, edits, cancel, duplicates, lost response, unknown outcome, injection, rate limit, retention, fake model and fallback |
| test_biometric_shifts.py | 7 | Punches assigned to the scheduled shift: first and last punch only, lone arrival or departure, double taps, every shift type, consecutive shifts, midnight start, unscheduled days, hand corrections kept |
| test_biometric.py | 8 | Device key, push endpoint, log upload, night-shift grouping, shift-length grouping, sync and set time |
| test_dashboard.py | 16 | ESS, attendance, payroll, matrix, organogram data |
| test_data_quality.py | 3 | Data accuracy checks |
| test_employee_change.py | 2 | CNIC / confirmation date change requests |
| test_leave_quota.py | 4 | Pro-rated quota on confirmation |
| test_letters_helpdesk.py | 6 | Letter templates, issuing, help desk threads |
| test_mailer.py | 3 | Email queued and sent after commit only |
| test_notifications.py | 4 | Who is notified |
| test_org.py | 9 | Departments, constants, records, settings |
| test_payroll.py | 30 | Payroll calculation, approvals, requests |
| test_payroll_bank.py | 11 | IBFT file, final disbursement import, processing entity follows the employee |
| test_payroll_upload.py | 3 | Payroll workbook upload endpoint |
| test_positions.py | 3 | Headcount |
| test_rehire.py | 7 | Rehire with new codes |
| test_report_import.py | 12 | Attendance detail, payroll summary, salary sheet and change imports, summary report columns |
| test_reports.py | 12 | Report engine, attendance summary (42 columns), range limits |
| test_requests.py | 7 | Request ownership and decisions |
| test_routing.py | 10 | Approval chains and levels |
| test_separation.py | 15 | Exit, clearance, interview, FnF, inactivation on approval |
| test_separation_policy.py | 11 | Resign reason glossary rules |
| test_staffing.py | 14 | Excel imports (employees, quota, balance, work schedule as shifts, shift list, overrides kept) |
| test_uploads.py | 7 | Upload templates (30 keys) and parsing |
| test_workflow.py | 9 | Generic records, bulk records, settings, audit |
| test_xlsx_dates.py | 4 | Date parsing in workbooks |

## Capacity and stress
`tests/test_capacity.py` guards the fixes the stress test led to (the busy-server 503, the async database session, pool settings, one read of the shared payroll lists per run instead of one per person, `parse_day` unchanged), and `tests/test_stress_tools.py` tests the stress tool's numbers, limits, recommendations and report. The load itself is not part of the suite (it needs a running server and minutes): see [19-stress-testing.md](19-stress-testing.md).

## What must never break

- `tests/test_access.py`: a login never gains permissions its template or grants do not give; nobody hands out more than they hold.
- `tests/test_auth.py`: lockout after 5 wrong passwords; setup tokens are not login tokens.
- `tests/test_requests.py`, `tests/test_routing.py`: employees see and cancel only their own requests; no forged requester or status.
- `tests/test_biometric.py::test_a_night_shifts_punches_stay_on_the_day_it_started`: a 06:29 morning punch is the thumb out of the night before, never the next day's thumb in.
- `tests/test_payroll_bank.py`: the IBFT line format (FT for UBL, IBFT otherwise, 9-digit UBL accounts, whole rupees).
- `tests/test_report_import.py`, `tests/test_staffing.py`: re-running an import changes nothing and never deletes hand-corrected data.
- `tests/test_uploads.py::test_every_template_downloads_with_its_columns_and_dropdowns`: raise the template count (30) when you add one to `upload_templates.json`.

## Gaps

- No frontend tests. Screens were checked by hand each round. A later step could add Playwright flows for sign-in, Amend Attendance, Employee Role and a payroll run (see [14-roadmap.md](14-roadmap.md)).
- No load or penetration tests.
- Tests run on SQLite: JSON column behaviour and server defaults differ from MySQL; `alembic check` covers the schema part only.

`tests/conftest.py` sets `AI_PROVIDER=none`, so no test ever calls a language model, whatever key the machine holds; `tests/test_chat.py` uses a fake provider where the model path is tested.

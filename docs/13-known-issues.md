# 13. Known issues, tech debt and gotchas

Read this when: something looks wrong, before you "fix" it, and before go-live.
Skip it when: you are adding a new screen unrelated to the items below.

## Must fix before go-live
0. **Security pass of 24 Nov 2026 needs four server steps** (`18-security-review.md`, "Server and deployment actions"): `alembic upgrade head` (adds `users.token_version`; the new code cannot read `users` on MySQL without it), `pip install -r backend/requirements.txt` (defusedxml), `npm audit fix` (Vite advisory GHSA-8g5g-mxqh-grgj), and the https / header / `.env` settings listed there.
0a. **TEMPORARY: the test site http://54.234.242.199:8084 runs without the encrypted gateway** (since 2026-12-01, owner's request): its frontend is built with `VITE_PLAIN_ORIGINS=http://54.234.242.199:8084` and its backend runs with `GATEWAY_ONLY=false` and `SESSION_COOKIE_SECURE=false`, so API calls, sign-in passwords and the session cookie travel in the clear and show in the browser's Network tab. Never build the production bundle with `VITE_PLAIN_ORIGINS`, and never copy those two `.env` lines to production. Remove all three once https is set up (`src/lib/gateway.ts` `plainOrigin`).
1. **Employee passwords are `123`** for all employee logins (owner's test instruction). Reset with setup links or `POST /users/{id}/reset-password`.
2. **No SMTP**: `SMTP_HOST` empty; only the in-app bell works. [UNKNOWN: mail server, sender]
3. **No hosting, TLS, backups or secrets store** configured. `JWT_SECRET` must be a fresh 48-character value in production.
4. **Payslip approval is one HR step**; HR → Finance → CEO levels are not configured.

## Data gaps (live database, 2026-10-24)
5. 622 of 710 September payslip employees have no Processing Entity (blank column in the Payroll Summary sheet).
6. 8 employees have schedule name `Night Shift` with no hours; no shift is planned for them.
7. The October/November 2026 hand-made `09:00 PM - 06:00 AM` schedules had blank days (Oct weekends; Nov Tue/Wed because day numbers were copied from Oct). Filled 2026-11-03 by `fill_missing_schedule_days`; some weekend days that already had a shift from the bad copy were left as work days (not flipped to OFF).
8. Attendance history exists only from September 2026; the Attendance Summary shows earlier days as absent or unscheduled. Summary workbooks covered 26-Dec-2025 to 21-Oct-2026.
9. About 20 employees have an elevated Role Template (HREntityCordinator, SystemAdmin ...) whose login is still `employee`; use "Apply to the login" per person.
10. One imported punch (2026-09-28, in 19:49, out 19:18) is wrong in the source and counts as ~23.5 hours.
11. 96 former employees have no leaving date (noted on the Employee Matrix).
12b. Manage Devices holds about 11 hand-entered test rows (type `test` or the site name, public IPs on port 4370, server address 100.27.99.249) next to the 10 proper devices; they only waste a timeout each round. Mark them Inactive or delete them. Device rows still carry a `Apex@1372` text in the password cell on a few test rows: a ZKTeco device password is a number.
12a. One legacy employee code `TEST 2` has letters; it stays until edited (codes are numbers now). 70 employees have a country name in the State profile field from the old data; the form now offers provinces.
12. 3 codes in the Inoviotech Schedules file (300107, 300110, 300112) do not exist as employees.

## Behaviour that looks wrong but is intentional
- **Signing out on one computer signs the login out everywhere**, and two different logins cannot be open in two tabs of one browser (decision 99).
- **The device key cannot be shown again** after it was created; Replace makes a new one (decision 102).
- **An employee cannot file an Employee Exit** (403): HR files it; the employee files a Resignation (decision 98).
- **A text typed as `<b>bold</b>` in any list is stored cleaned**, and `<script>` and the like disappear on save (decision 101).
- **Reading a device on the company network on a port other than 4370 is refused** until the port is added to `DEVICE_PORTS` (decision 103).
13. A stray punch outside every shift window on a scheduled day is not stored.
14. The server rejects a time out earlier than the time in on the same date; the screen sets the next day itself.
15. Imports never overwrite `amend`, `request` or `upload` attendance days, nor payslips made by a payroll run.
16. HR assigning SystemAdmin changes the label only; access changes need `write:access`.
17. Sandwich/Club days, Special Holidays and break time are always 0.
18. Reports are plain tables; FlowHCM's page layouts are not reproduced; 18 reports are marked unsupported.
19. Attachments keep the file name only.

## Tech debt
20. No frontend tests; verification is manual.
21. `AppProvider` loads every employee into memory after sign-in (about 1,120 today; fine, but watch at 5,000+).
22. Dates on `employees`, `announcements`, `polls` and the typed request tables are strings, not `Date`.
23. Two parallel request mechanisms: `req:*` list records (used everywhere) and the typed `attendance_requests` / `leave_requests` tables (legacy endpoints).
24. Older template names in `RoleTemplates` records coexist with `role_templates`.
25. `CatalogPage` is a long if-chain dispatcher; `RequestPage.tsx` is 936 lines; `style.css` is one 1,000-line file.
26. Payroll engine runs calendar months although the company cycle is 26th to 25th; hourly/daily salary types, overtime slabs, proration, opening tax not applied.
27. Geo-Location, System Configuration switches, Email Domain Setting and Document Management are stored but not enforced.
28. `scripts/` at the repo root holds Playwright screenshot tooling unrelated to the product.
29. The `dist/` build output sits in the working tree; it is git-ignored, so it is a stale local build, not a release.

## Gotchas
30. Restart uvicorn after Python edits; restart Vite when it reports a missing export (stale module).
31. On Windows, shell heredocs with Python or JS break on quoting; write a small patch script file instead.
32. `toISOString().slice(0, 10)` gives yesterday's date early in the morning in Pakistan; use `src/lib/dates.ts`.
33. `overflow: hidden` on `.sidenav` kills its scroll; it must stay `overflow-y: auto`.
34. Generic class names collide (`.switch` vs the Reports toggles); use specific names.
35. The full backend suite takes about 5 minutes; run a single file while iterating.
36. Branch is `staging2` locally with no remote branch of that name yet; `origin` has `main` and `staging`.
37. Checking 20 devices that cannot be reached takes up to 10 seconds per device (5 seconds on each address); a tab that opens Manage Devices shows Checking until then.
38. A plain `status` query key is the Employee Status filter; a request report that needs the request status must use `request_status` (Advance Salary, Allowance, Deduction, Loan and Reimbursement reports still read `status` through `request_rows`).
- `tests/test_dashboard.py::test_dashboards_use_the_last_loaded_day_when_nothing_newer_is_there` fails on 27 Oct 2026 (`Present On Holiday` instead of `Present`): it builds its days from today's date and a holiday falls on its day. Not caused by a code change; fix the test to pick a non-holiday day.
- Email is built (Organization Settings > Email Settings) but no mail server is entered, so Send on Email, notification emails and poll emails do nothing until the owner enters one.
- FirstlineHR (and the other elevated role templates) are not applied to the logins of the people who hold them: such a login is `employee` and cannot write employees. The owner chose on 27 Oct 2026 to leave it as it is.
- HR Assistant: the OpenAI call was not verified live (the key in this machine's environment answered HTTP 401), so AI understanding is untested against the real service; the rules path and a fake provider are tested. `chat_sessions` must be created on the live database with `alembic upgrade head` before the popup works there. Leave attachments, other languages and a Retry for requests that need a document are not supported in chat. Overlapping leave is refused only in the chat, not on the Leave Request form. The assistant does not cancel a request that was already submitted. Details: [06-logics/chat-assistant.md](06-logics/chat-assistant.md).
- Web Attendance (the Mark button of the ESS dashboard, `dashboard.mark_attendance`) assigns the mark to the calendar day, not to the shift: a night-shift employee who marks out after midnight starts a new day instead of closing the shift. Biometric punches do not have this fault (see 06-logics/biometric.md). A punch outside the 4-hour window of every shift of a scheduled day (for example someone leaving 5 hours after the end) is not stored.
- System Logs: no history before the table existed (28 Oct 2026); lines are never deleted (no retention rule yet, add one before the table grows into millions of rows); behind a reverse proxy set `TRUST_FORWARDED_FOR=true` or every line shows the proxy's address; the Data Logs screen shows at most the newest 5000 lines of a search; logging is by API call, so the module of a line is worked out from the address (an unknown address counts as Organization); the Exception Logs tab has no data.
- Request lists and Schedule: the row checkboxes can be ticked (and select-all works for the page) but nothing acts on the selection yet (no bulk approve, reject or delete).
- Entity Rights: raw SQL is not narrowed (none is used today); per-employee `payroll-*` lists are matched by employee code in their first cells, so a list that keeps the employee elsewhere would show other entities' rows; the Employee Role upload sample (`employee-role` template) lists 12 template names and not the new one (the upload accepts it); an entity-limited login still sees the organisation-wide lists (departments, constants) because they are not per employee; an employee whose Employee Group is empty is outside every limited login.
- Payroll sheet (Employee Payslip Detail): PayrollStartDate / EndDate follow the payroll setup's cycle start day, so a setup still on the 1st shows 1st to month end (the sample sheet is 26th to 25th); ExemptedAbsentDays is always 0; the earnings columns are the payslip's lines, so Basic + allowances may not add up to Total Earnings when a setup's allowance titles are a split of the gross.
- Security: the remaining risks after the 28 Oct 2026 penetration test are listed in `docs/18-security-review.md` (no CSP/HSTS in the repo, chunked uploads, unpinned Python dependencies, default password `123`, a FlowHCM credential in git history).

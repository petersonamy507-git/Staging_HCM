# Logic: Organization (constants, catalogs, polls, holidays, positions, settings)

Read this when: you change a "Manage ..." list, a settings screen, polls, announcements, holidays or positions.
Skip it when: the change is a request or an engine rule.

## Where the code lives
- Frontend definitions: `src/data/constants.ts` (46+ constants incl. `processing-entity`, `vendor`, `employee-bank`, `resign-type`, `bank-branch`), `src/data/orgCatalogs.ts` (project, task, month close, day close, employee geo, location, custom field, biometric device, email domain), `src/data/catalogs.ts` (Attendance and Leave Settings tabs), `src/data/payrollCatalogs.ts`.
- Generic table: `src/components/lists/CatalogTable.tsx` (filters, page or modal form, bulk add, `lines`/`rows` fields, `addVariants`, `stationPercent`, row menu Edit/Delete/Sync Now/Set Time, CSV import, bookmark).
- Pages: `ConstantPage.tsx`, `DepartmentPage.tsx`, `AnnouncementPage.tsx`, `PollPage.tsx`, `GazettedHolidaysPage.tsx`, `PositionsPage.tsx`, `GeoLocationPage.tsx`, `CompanySettingsPage.tsx`, `DocumentManagementPage.tsx`, `CardTemplatePage.tsx`, `OrganizationSettingsFrame.tsx` (left menu: System Configuration, Custom Fields, Company Settings, Biometric Device Settings, Document Management, Card Template, Email Domain Setting), `SystemLogs.tsx`, `ModuleSettings.tsx`.
- Backend: `endpoints/workflow.py` (`/records/{screen}`, `/records/{screen}/bulk`, `/settings/{screen}`, `/audit-logs`), `endpoints/org.py` (departments, announcements, polls, positions), `services/polls.py`, `services/positions.py`, `services/separation_policy.py` (Resign Type glossary seed).

## Rules
1. A constant is `list_records` rows under `constant-<id>`; `cells` follow the `fields` order of its `ConstantDef`. Status Active/Inactive; delete is soft. Dependent selects (`from`, `parentField`, `matchField`) filter options by a parent constant.
2. Every list with an Add button has Edit and Delete in its row menu; menus open above the table. Departments cannot be deleted while employees remain.
3. Reading `constant-*` and `catalog-*` screens and `project` needs only a login; writing needs `write:record` (`payroll-*` also `write:payroll`).
4. **Gazetted Holidays** (`gazettedHolidays`): `[Holiday, Date, Stations, Status, {details}]`; attendance reads date and stations only.
5. **Polls**: title, question, start and end date, two or more distinct options, audience filters (status, country ... designation, gender, exempted employees); only matching employees see and vote; a vote can be changed until closed; Repost runs a poll again from today. **Announcements**: kind News, dates, audience, exempted, file name only. The User / employee role may list and open details (`read:announcement`); Add / Edit need `write:announcement` and Delete needs `delete:announcement` (API and AnnouncementPage buttons).
6. **Positions and headcount** (`catalog-position`): `[designation, department, employee group, station, approved headcount, notes]`; an active employee fills the most specific matching position.
7. **Month Close / Day Close**: Add creates one record per matching active employee via `POST /records/{screen}/bulk`; Process Overtime stores chosen days and people. These do not lock payroll yet.
8. **Geo-Location Restriction** (`org-employee-geo`): For Login / For Attendance switches, IP, mobile id per employee; Location Details list; stored only, not enforced at sign-in.
9. **System Configuration** (`org-system-config`): ON/OFF switches per module saved on change; most do not change behaviour yet.
10. **Company Settings**: name, account manager, employee limit, URL, dates, logo (settings screen). **Document Management**: which modules may carry attachments (storage 0, attachments not stored). **Card Template**: fields placed in fixed order. **Email Domain Setting**: allowed domains recorded, not enforced.
11. **Biometric Device Settings**: device key, log upload, Manage Devices list (`org-biometric-device`) with Sync Now and Set Time. See [biometric.md](biometric.md).
12. **System Logs** (`SystemLogs.tsx`, `services/system_log.py`): vertical tabs (`.inner-nav.log-tabs.vertical`, the only vertical tab set). Needs `read:datalog` (Data Logs tab) and `read:lastlogin` (User Last Login tab), each its own permission under Administration in Role Templates (migration `e6a2c9d4b7f1` copied them to everyone who held `read:audit`) (Super Admin and Developer; any Role Template can grant it). Filters start hidden; Apply asks the server (`/system-logs/data` or `/last-logins`), nothing is shown before Apply.
    - **Data Logs** is a real log in the `system_logs` table, one line per event: Login, Login Failed (the e-mail tried, never the password), Logout (the user menu's Logout calls `POST /auth/logout`), and every successful Create / Update / Delete / Approve a person makes through the API, plus View when they open one record, a report (ReportView) or the dashboard (DashboardView). Lists loading, notifications, the HR Assistant and the System Logs screen itself are not logged, nor are refused or failed calls, and the same view again within a minute is one line. Module comes from the address (employees = Employee, leave-requests = Leave, `/records/<screen>` by a word in the screen name, anything unknown = Organization); Module for sign-ins is Dashboard.
    - Each line keeps the time (server time), the IP address (the proxy's address unless `TRUST_FORWARDED_FOR=true`), the screen size the browser reported and the call (`POST /departments`, shown when the mouse is over the Action). Country to Group next to a line are the person's current record, not a copy from that day.
    - **User Last Login** shows each login's latest Login line (a login that never signed in since this was added is not listed).
    - A screen shows the newest 5000 lines of a search and says so; narrow the dates. Mark / UnMark is kept on the page only. Exception Logs tab stays hidden.
    - Writing a line happens after the answer has gone out and never fails the request; if the `system_logs` table does not exist yet, requests work and one warning is logged.
13. **Resign Type** glossary: 26 voluntary and 44 involuntary reasons with category, rehire, cooling-off, notice deduction; seeded by `separation_policy.seed` from `backend/seed/separation_reasons.json`.
14. **Processing Entity** constant (`constant-processing-entity`): name only; options Inovio, Orion, Apex, PSEB created from the disbursement import.

## Sample
`POST /records/constant-processing-entity` `{"cells": ["Codex"], "status": "Active"}` → the Processing Entity dropdown on Employee information offers Codex.

## Tests
`backend/tests/test_org.py` (9), `test_workflow.py` (9), `test_positions.py` (3), `test_separation_policy.py` (11).

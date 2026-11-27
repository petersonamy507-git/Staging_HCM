# Logic: leave

Read this when: you change leave requests, balances, quotas or the leave filters of attendance.
Skip it when: you only change attendance punches.

## Purpose
Count working days, check leave policy, keep balances from imported quotas plus requests made here, and allot quotas on confirmation.

## Where the code lives
- `backend/app/services/leave.py`: `parse_day`, `HolidayCalendar`, `holidays`, `leave_type_cells`, `policy_problem`, `working_days`, `Line`, `summary`.
- `backend/app/services/leave_quota.py`: `after_employee_change` (pro-rated quota on confirmation).
- `backend/app/api/v1/endpoints/leave.py` (`/leave/days`, `/leave/summary`), `endpoints/staffing.py` (quota and balance views), requests under `req:leave-request` and `req:compensation-leave` via `endpoints/requests.py`.
- Frontend: `src/data/requests.ts` (specs `leave-request`, Compensation), `RequestPage` side panel `leave-summary`, Leave Settings tabs in `src/data/catalogs.ts` (`catalog-leave-type`, reason types, compensatory leave, general leave settings).
- Tables: `leave_quotas`, `leave_balances` (imported), `list_records` `req:leave-request`, `catalog-leave-type`, `gazettedHolidays`.

## Rules
1. Working days are Monday to Friday minus gazetted holidays for the employee's station (`gazettedHolidays` cells: `[Holiday, Date "23-Mar-2026", Stations, Status, {details}]`). Half Day counts 0.5, Quarter Day 0.25.
2. Entitlement per type comes from the imported Employee Leave Quota (`leave_quotas.allowed`, `carried_over`, `compensatory`); taken and pending add the leave requests filed in this application (`summary`).
3. Leave type options (`catalog-leave-type` cells) decide paid or unpaid (cell 6 "No" = unpaid), attachments, half day, carry over and encashment (off per company rule: everything lapses).
4. Policy (`policy_problem`): on probation or notice period only sick leave; the balance must cover the days; documents for medical, Hajj, maternity when the type requires them.
5. Approval route default for `leave-request`: Line Manager then HR (`DEFAULT_CHAINS` in `endpoints/requests.py`); HR may decide out of turn (Forcefully Approved).
6. An approved leave becomes the day status Leave / Half Day Leave / Quarter Day Leave in attendance (`attendance.leaves`), paid or unpaid by type (LWOP feeds payroll).
7. Confirmation: when `employment_status` moves from Probation to a confirmed status, `leave_quota.after_employee_change` allots the year's entitlements pro-rated from the confirmation month to December; nothing is allotted on probation.
8. Placeholders until HR confirms: maternity 90, paternity 7, Hajj 14 days.

## Edge cases
- Leave days ignore the employee's own schedule (weekend = Saturday and Sunday for everyone).
- No sandwich rule; club and sandwich columns are always 0.

## Sample
`GET /leave/days?from_date=2026-03-02&to_date=2026-03-06&duration=Full Day` with no holidays → `{days: 5}`.

## Tests
`backend/tests/test_leave_quota.py` (4), leave parts of `test_attendance.py`, `test_requests.py`, `test_routing.py`.

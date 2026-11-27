# Logic: dashboards

Read this when: a dashboard card shows wrong numbers or a card is added.
Skip it when: the underlying module is wrong.

## Where the code lives
- `backend/app/services/dashboard.py` (`scope`, attendance of a day, payroll cards, matrix, organogram, ESS data, reminders, `options()` incl. `religion`, `MAX_CELLS`, `MAX_PHOTO_CHARS`), `services/host_metrics.py`, `services/request_meter.py`, `endpoints/dashboard.py`.
- Frontend: `src/components/pages/DashboardPage.tsx`, `src/components/dashboard/*` (Ess, Attendance, Payroll, Matrix, Organogram, System, `Charts.tsx` SVG charts, `Common.tsx`), `src/data/dashboard.json`.

## Rules
1. Tabs: ESS and Organogram for everyone; Attendance, Payroll (also Finance) and Employee Matrix for HR (`canOpenDashboard`). Recruitment, Help Desk and Trend tabs are placeholders. **System** (`/dashboard/system`) is the computer and the website (CPU, memory, swap, disks, process, database ping, call counts and slow calls). It is live and not stored. Only a login whose permissions are `*` and the hidden developer can open it (`host_metrics.may_see`); everyone else gets 404. The page refreshes every 5 seconds and is not written to System Logs.
2. **ESS**: user card with birthdays and anniversaries and MY INFO (photo change via `PUT /dashboard/ess/photo`); attendance month bars with scheduled and worked hours; web Sign In / Sign Out (`POST /dashboard/ess/mark`, employees with web attendance only; the first mark is the in, later marks move the out); missing and absent entries linking to the attendance request form; leave balance; My Requests and My Approvals; team; payslips; news; polls.
3. When attendance is loaded only up to an earlier day (`attendance.data_through`), dashboards show that day and mark later days as No Data, not absence.
4. **Attendance dashboard**: Day selector (Today/Yesterday), Quick View statuses, in/out activity, department summary, Biometric Device card, Auto Reminders (missing salary, schedule or leave quota, probation, three consecutive absences, expiring CNIC/passport/visa, open positions, PF contribution pending).
5. **Payroll dashboard**: totals from net salary of non-rejected payslips; High Salaries cards by highest single net; "Wise" cards by totals.
6. **Employee Matrix**: gender from profile, age from birth date, exits from leaving dates (96 former employees without a leaving date are noted); the world map is not drawn.
7. **Organogram**: from Employee Reports To; "+" loads direct reports, Expand up to six levels (300 people), PDF prints.
8. Scope filters are comma-separated multi-selects; empty means everything.

## Tests
`backend/tests/test_dashboard.py` (16). `backend/tests/test_system_dashboard.py` (the System tab: full access and the developer see it, other roles get 404, the answer has no password or connection string).
- ESS month = pay cycle (29 Oct 2026): `ess_overview` uses `att.cycle_start_day(db)` and `att.period_of`, so with Month Start Day 26 a "month" is 26th to 25th and is named after the month it ends in; `_cycle_end_month` says which cycle a day is in (from the 26th on: the next month). The chart shows the day name under each date and the hover box a 12-hour clock.

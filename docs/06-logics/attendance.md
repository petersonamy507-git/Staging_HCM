# Logic: attendance (shifts, schedules, punches, status, close)

Read this when: you change how a day gets its shift or status, how punches are stored, or the Attendance screens.
Skip it when: you only change leave or payroll amounts (see their files).

## Purpose
Turn shifts, schedules, punches and leave into a status per employee per day, and monthly totals for payroll.

## Where the code lives
- `backend/app/services/attendance.py`: `Shift`, `Plan`, `DayResult`, `shifts`, `plan`, `pay_month`, `schedule_reach`, `punches`, `leaves`, `evaluate`, `refresh_status`, `close_summary`, `penalty_rules`, `set_override`, `check_punch`, `check_request`, `apply_approved`, `grace_minutes`, `cycle_start_day`, `period_of`, `data_through`.
- `backend/app/services/shift_freeze.py`: when Shift Plan start/end/overnight cells change, snapshot the old times and retarget past template/override days (wired from `PUT /records/catalog-shift/{id}`).
- `backend/app/services/punches.py`: `parse_log`, `shift_days`, `ingest` (biometric, see [biometric.md](biometric.md)).
- `backend/app/api/v1/endpoints/attendance.py`: Amend Attendance, Amend Employee Shift, Repost, Close, Schedules, uploads.
- Frontend: `src/components/attendance/*`, `src/lib/attendance.ts`, `src/lib/dates.ts` (`endDateOf`, `clock12`).
- Tables: `attendance_days`, `shift_overrides`, `schedule_templates`, `work_schedules`, `attendance_reposts`; records `catalog-shift`, `catalog-attendance-penalty-rule`, `gazettedHolidays`; settings `attendance-general`.

## Inputs
- Shift Plan rows `catalog-shift`: cells `[name, code, start "HH:MM", end "HH:MM", minStart, maxStart, prevDay, nextDay "Yes"/"No", hasBreak, breakFrom, breakTo, signIn, signOut, signOutStart, signOutEnd, ruleBased, lateFrom, lateTo, lateStartNext, lateEndNext, earlyFrom, earlyTo, earlyStartNext, earlyEndNext, halfFrom, halfTo, halfStartNext, halfEndNext, shortHours, shortBetween, absentHours, absentBetween]` (32 positions; the first 13 are what the attendance engine reads, the last 19 were added on 28 Oct 2026 so the Shift Plan Detail Report can print what FlowHCM keeps with a shift; older rows are shorter and the report shows "--" for the missing ones, and nothing in the attendance rules reads them yet). 17 shifts in the live data (e.g. `0900 PM 0600 AM` 21:00 to 06:00 overnight, `0300 PM 12 AM` 15:00 to 00:01).
- `work_schedules` (employee → schedule name per month) and `schedule_templates.days`.
- `shift_overrides`, `attendance_days`, approved leave requests, gazetted holidays, grace minutes.

## Rules
1. **Shift of a day** (`plan`): the override for that day, else the shift the employee's schedule template names for that day number, else none. With no shift, Monday to Friday are working days without fixed times and the weekend is off. `MAX_PLAN_CELLS = 150,000` employee-days per call; `MAX_DAYS = 62` for day-level screens and reports.
1a. **Shift Plan timing change** (`shift_freeze`): editing start, end, prevDay or nextDay on an Active shift applies the new times across the **open pay cycle** (from the cycle 26th through the 25th and later). Only days **before** that cycle start are frozen on an Inactive snapshot `{shift} · until {cycle-start}`; `shifts()` resolves Inactive rows so older cycles keep their Scheduled Hrs. Pickers still list only Active shifts.
1b. **A schedule covers its whole pay cycle** (`plan`, 17 Nov 2026, decision 95): with Month Start Day 26, a day from the 26th belongs to the next month's cycle (`pay_month`). It takes the shift the person's schedule of that month has on the same weekday (`_weekday_shifts`: the shift seen most often on that weekday). Example: moving someone to a 10 PM schedule for November also puts 26–31 Oct on 10 PM. This holds on every screen (ESS chart, Amend Attendance, Amend Employee Shift's schedule column, Attendance Close, reports), for stored statuses and for device punch grouping. A day override still wins. A day keeps its own month's shift when the person has no schedule in the next month. Days before `CYCLE_PLAN_FROM` (26 Oct 2026) keep the calendar-month plan, so closed and paid cycles do not change. Changing, assigning, copying or uploading a month's schedule reposts `schedule_reach` (the 26th before to the month end). Punches entered by hand are kept; only their status is recomputed. Saved payslips are not touched. Device days regroup on the device reader's next round.
2. **Status** (`evaluate`): gazetted holiday → Gazetted Holiday (Present On Holiday / Missing Att On Holiday when punched); approved leave → Leave, Half Day Leave or Quarter Day Leave; off day → Holiday; working day → Present (in and out), Missing Attendance (one punch), Absent (no punch and the day has passed).
3. **Flags**: Late when in is after shift start plus `lateGraceMinutes` (default 30, the company rule); Early when out is before shift end minus `earlyGraceMinutes` (default 0; the Attendance Detail import saved 15 to match the old system).
4. **Worked time**: out minus in; when out is earlier than in it is the next day. `date_out` is stored as the next day for night shifts.
5. **Status is persisted** on `attendance_days.status/flags` by `refresh_status`, called after saves, uploads, device reads, approved requests and Attendance Repost.
6. **Punch sanity** (`check_punch`): no future day; out must be after in on the given dates ("For a night shift set Date Out to the next day."). The Amend Attendance screen sets Date Out to the next day itself when the out time is earlier than the in time and no date was typed (`outDateFor` in `AmendAttendance.tsx`).
7. **Sources** on `attendance_days`: `device`, `upload` (register upload or import), `amend`, `request`, `app`. A device read never overwrites `amend`, `request` or `upload` days that have a time.
8. **Attendance Close** (`close_summary`): per employee for a month (pay cycle start from `cycle_start_day`, default 1): total, scheduled and paid days (a month is always **30 paid days**, `PAY_DAYS`: 30 for a month worked from its first day whether the cycle has 28, 29, 30 or 31 days, the days employed up to 30 for a joiner, less absent and unpaid leave days; `total_days` is 30 too, 10 Nov 2026), present, holidays, gazetted, absent, missing, LWOP, sandwich and club (always 0), penalties from the Attendance Penalty Rule list (e.g. 3 lates = 1 day), total deduction, overtime buckets.
9. **Attendance Register upload**: one cell per date with P, P(L), A, H; P(L) is written as grace + 15 minutes late; A and H clear punches.
10. **Approved requests** (`apply_approved`): an attendance request writes its punches with source `request`; a shift request sets an override; a shift transfer swaps two employees' shifts for the range.
11. **Schedules**: `POST /schedules` creates a template (unique name+year+month); assigning employees moves them off any other schedule of that month; `copy` copies by day number; the unscheduled list and upload fill `ScheduleName` per employee.
12. **Repost** recalculates statuses for a range and records a row in `attendance_reposts`.
13. **12-hour display**: all attendance screens show times as `09:00 PM` (`clock12`); inputs stay native `type="time"`.

## State transitions of a day
none → punched (device/upload/amend/request) → status computed (Present/Missing/...) → changed by amend (source `amend`, protected) → recomputed by repost.

## Edge cases
- A schedule named after its hours (`09:00 PM - 06:00 AM`) is created by the Work Schedule import with the shift on weekdays and OFF on weekends. Hand-made Oct/Nov 2026 copies that left some days blank are repaired by `report_import.fill_missing_schedule_days` (weekday = the template's usual shift, Saturday/Sunday = OFF); run `scripts/fill_missing_schedule_days.py` after a bad paste.
- 8 employees have schedule name `Night Shift` with no hours: no shift is planned for them.
- Employees planned day by day from the Attendance Detail import keep per-day overrides when the Work Schedule sheet moved them to another shift.
- One imported punch (2026-09-28, 19:49 in, 19:18 out) is wrong in the source and now counts as ~23.5 hours.
- Half Day, Short Day, Absent For Short Time, Quarter Day Leave appear in the Type filter but only the leave-based ones are computed; Sandwich/Club and Special Holidays are 0.

## Sample
Employee on `0900 PM 0600 AM`, 23 Oct 2026, punches 21:30 (23rd) and 06:29 (24th) → `attendance_days` row day 2026-10-23, `date_in` 2026-10-23 `time_in` 21:30, `date_out` 2026-10-24 `time_out` 06:29, status Present, flags [] (30 minutes grace). Amend Attendance shows Sch InDate 23/Oct/2026, Sch OutDate 24/Oct/2026, Time In 09:00 PM, Time Out 06:00 AM.

## Tests
`backend/tests/test_attendance.py` (incl. `test_shift_timing_change_keeps_past_scheduled_hours`), `test_cycle_shift.py` (shift change over the whole 26–25 month), `test_biometric.py` (8), `test_report_import.py`, `test_reports.py`.
- Schedule editor (Add / Edit Schedule, `SchedulePage.tsx`): the days are entered week by week in the browser. The editor is drawn as FlowHCM draws it (28 Oct 2026): one bar (name, year, month, the week buttons, Copy), a column per day headed `Thu - 1October` with the shift card (name and code, date range, time range, Grace Time, Break) and an Add New Shift strip. The shift picker lists Shift Code, Name, Start, End, Grace Time, Active and Multiple Day Shift with Skip & Finish, Assign & Finish and Update & Finish. The two icons on a card copy its shift to every day of that week (overwriting them) and remove it; Copy in the bar repeats the week on screen on the same weekdays of the rest of the month. Save Week (on every week) saves the schedule with every day entered so far (the first press creates it, later ones update it; Year and Month lock after the first save) and stays on the days; Next on the last week still saves and moves on to the employees. The API is unchanged: `POST /schedules` then `PUT /schedules/{id}` with the whole `days` map.
- Schedule roster (28 Oct 2026): "View / Set Shift" under a schedule's Employees count opens a popup (`Roster` in `SchedulePage.tsx`) with the employees on that schedule this month and the unscheduled active employees (no schedule at all that month) with search and tick boxes. Set Shift calls `POST /schedules/roster` which puts the ticked people on the schedule (`_assign`, same as Upload Excel and Change Schedule), skips anyone already scheduled that month, reposts their attendance status and audits it. Works for imported schedules without a day plan. `GET /schedules/roster` returns both lists. Employees already on the shift can be ticked and taken off with Unschedule (after a confirmation), `POST /schedules/roster/unschedule`: their schedule row for the month is deleted whatever its source, their attendance status is reposted and it is audited.
- Joining date in the close figures (29 Oct 2026): `close_summary` skips every day before the employee's joining date (not scheduled, present or absent), so a mid-cycle joiner no longer shows the days before joining as Absent in Attendance Close, the payslip counts or Apply Auto Deduction for Absence.
- No shift, no record (29 Oct 2026): Amend Attendance asks for `scheduled=true` and so lists only the days that have a shift name (`att.plan(...).shift`, OFF included); the ESS dashboard returns `has_shift` (any planned shift in the viewed month) and its attendance cards show "No Record Found" when it is false.

- Missing Attendance (one punch) counts as Present in `close_summary` (Missing Att On Holiday as Present On Holiday) and in every dashboard and report present count via `attendance.is_present`; `Summary.missing` still counts it for Missing Entries and the penalty rule.

- Set Shift (Schedule roster popup): `POST /schedules/roster` puts the chosen active, unscheduled employees on the schedule for its month and, for each month in `also_months`, on the schedule of the same name there (`_set_on_schedule`); people already scheduled in a month are left alone, a month without that schedule is reported in `missing`.

## Attendance Request Comparison: Previous Data (26 Nov 2026)
- `services/attendance.remember_previous` writes `PreviousInDate/Time` and `PreviousOutDate/Time` into the request's values from the `attendance_days` row of the Attendance Date, when the request is filed and when it is edited. The server does it for every filer (employee, HR, HR Assistant); values sent by the form under these keys are dropped.
- The dialog (`AttendanceComparison` in `RequestPage.tsx`) shows them in red/green beside the requested times. A Pending request without them (filed before this rule) shows the day as it is now; an approved one from before shows none.

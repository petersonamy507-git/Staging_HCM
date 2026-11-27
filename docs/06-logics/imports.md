# Logic: importing FlowHCM exports

Read this when: a new workbook from the old system must be loaded, or an import gives wrong counts.
Skip it when: data is entered through the screens.

## Where the code lives
- `backend/scripts/import_xlsx.py`: CLI, detects the kind of each file, orders them by `ORDER`, `--dry-run` rolls back.
- `backend/app/services/xlsx_import.py`: `read_rows`, `header_at`, `kind_of`, `text`, `clean`, `cut`, `MONTHS`, `employee_index`, `import_employees`, `import_leave_quota`, `import_leave_balance`, `import_work_schedule`, `HANDLERS`, `ORDER`, `REPORT_KINDS`, `KINDS` (employee sub-uploads: specific, rehire, assets, dependants, education, history), `CONSTANT_SOURCES`, `employees_workbook` (export).
- `backend/app/services/report_import.py`: `Employees` (code lookup tolerant of leading zeros), `kind_of`, `TITLES`, `HANDLERS`, `ORDER`, `import_payroll_summary`, `import_payroll_disbursement`, `import_salary_sheet`, `import_salary_change`, `import_attendance_detail`, `import_payroll_comparison`, `import_shift_list`, `shift_label`, `ensure_shifts`, `schedule_range`, `shifts_for_schedules`, `ensure_month_schedule`, `month_days`, `short_schedule`, `ACTOR = "Legacy import"`, `LEGACY_EARLY_GRACE = 15`.
- `backend/app/services/request_who.py`: name/code/snapshot for imported requests.
- Endpoints: `POST /employees/import`, `POST /employees/import/{kind}`, `POST /payroll/upload`.

## Detection (`kind_of`)
1. First cell `EmployeeCode` → `employees` (74-column template).
2. Titles in the first 4 rows: "leave quota report", "leave balance report", "work schedule".
3. `report_import.kind_of`: a header row containing `Shifts`, `Code`, `EmployeeName` → `shift-list`; a "Processing Entity" cell in the first 12 rows → `payroll-disbursement`; titles "payroll summary", "salary sheet report", "salary change report", "attendance detail", "payroll comparison".

## Rules per kind
1. **employees**: upsert by code; departments and name-only constants created when missing; fields without a column go to `profile`; logins not created.
2. **leave-quota** (`leave-quota:<year>`), **leave-balance** (`leave-balance:<year>-<mm>`): replace rows of the same source; `figures` keyed by column titles.
3. **work-schedule** (`work-schedule:<yyyy>-<mm>`): columns `S#, EmployeeCode, PunchCode, EmployeeName, Station, Department, Group, DesignationName, ScheduleName, Month, Year`. A ScheduleName shaped like `09:00 PM - 06:00 AM` is a shift: matched to the Shift Plan by start and end within 2 minutes (`11:59 PM` meets `12:00 AM`), created when new (`ensure_shifts`, overnight when end <= start), and the month gets a schedule of that name (shift on weekdays, OFF on Saturday and Sunday, `ensure_month_schedule`). An employee already planned day by day keeps that plan while it works the sheet's shift; otherwise the sheet replaces it and the old plan's days are kept as `shift_overrides`. Names without hours (e.g. `Night Shift`) are assigned but get no schedule.
4. **shift-list** (Inoviotech Schedules: `Code, PunchCode, EmployeeName, Station, Department, Shifts` with values like `8pm to 5am`): no month, so it fills the current month; `wfh`, `-` and blanks are skipped; same shift and schedule creation as above.
5. **payroll-summary**: one approved payslip per employee and month, every deduction column kept as a payslip line; payroll setups created per employee group.
6. **payroll-disbursement**: see [bank-advice.md](bank-advice.md).
7. **salary-sheet**: monthly salary, payment method and bank details; attendance days and earned basic on the month's payslip.
8. **salary-change**: approved salary-change requests (history); the latest change becomes the current salary.
9. **attendance-detail** (37 columns `S#, E.Code, ..., Shift, Day, Schedule Date IN/OUT, Schedule Time IN/OUT, Actual Date/Time IN/OUT, OT Before/After Time, Worked Time, Late Time, Short Time, Excess Time, In/Out Location, Approved/Calculated OverTime, Remarks`): per-day shifts become schedule templates (one per pattern, named `<shift> - n`) and `work_schedules` rows (`attendance-detail:<yyyy>-<mm>`); punches become `attendance_days` with source `upload` (`date_out` = next day when out < in); `On Leave(<type>)` remarks become approved leave requests; new shifts are added; early grace 15 saved when none exists.
10. **payroll-comparison**: not loaded; totals compared with payslips and differences printed.
11. Rows that cannot be matched to an employee are counted (`... without an employee record`), never dropped silently. Payslips made by a payroll run and hand-corrected attendance days are never replaced.

## Sample run (2026-10-23/24, live database)
`import_work_schedule` on `1792534645B-WorkSchedule.xlsx` (723 rows, September 2026): 15 shifts matched, 15 schedules added, 711 employees kept on their day-by-day plan, 4 plans replaced. `import_shift_list` on `InoviotechSchedules.xlsx`: 86 scheduled for October 2026, 10 schedules added, 3 rows without hours, 3 unknown codes. Attendance Detail (20,617 rows) agrees with the engine on all schedule dates and times after 92 per-day overrides.

## Tests
`backend/tests/test_staffing.py` (14), `test_report_import.py` (12), `test_xlsx_dates.py` (4), `test_payroll_upload.py` (3), `test_uploads.py` (7).

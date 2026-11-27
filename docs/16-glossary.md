# 16. Glossary

Read this when: a word in the code, the screens or the HR documents is unclear.
Skip it when: you know FlowHCM and Pakistani HR terms already.

| Term | Meaning in this project |
| --- | --- |
| FlowHCM / Basecamp | The hosted product being replaced (ourbasecamp.flowhcm.com). All screens are modelled on it. |
| InovioHCM | This product. Logo text "Inovio HCM.ai". |
| Entity / Employee Group | The company an employee belongs to (Synexio, JD Tech, ...). Stored in `employees.employee_group`. Prints on letters. |
| Processing Entity | The company that pays the salary (Inovio, Orion, Apex, PSEB). Profile key `ProcessingEntity`; list at Organization > Constant > Processing Entity. |
| Station | A site or office (NTP INV, ALP JD, ...). `employees.station`. |
| Vendor | Outsourcing vendor of an employee (e.g. "Out Source"). |
| Punch code | The number the biometric device knows the employee by. `employees.punch`. Must equal the device user id. |
| Thumb in / thumb out | First and last device punch of a shift. See [06-logics/attendance.md](06-logics/attendance.md). |
| Shift | A named working window from Attendance Settings > Shift Plan, e.g. `0900 PM 0600 AM` (21:00 to 06:00, overnight). Record screen `catalog-shift`. |
| Schedule (template) | A month plan: day number to shift name, or `OFF`. Table `schedule_templates`. |
| Work schedule | The assignment of one employee to a schedule name for a month. Table `work_schedules`. |
| Shift override | One employee, one day, one shift, overriding the schedule. Table `shift_overrides`. |
| Attendance day | One employee's punches for one day plus the computed status. Table `attendance_days`. Sources: `device`, `upload`, `amend`, `request`. |
| Amend Attendance | HR screen to correct punches. |
| Attendance Close | Monthly totals per employee (present, absent, LWOP, penalties) that feed payroll. |
| Late / Early | Flags: in after shift start plus grace (30 minutes by default); out before shift end minus early grace. |
| LWOP / LWP | Leave without pay. |
| Gazetted holiday | A public holiday from Organization > Gazetted Holidays (screen `gazettedHolidays`). |
| Request | Any self-service form (leave, attendance, transfer, loan ...). Stored as `list_records` rows under screen `req:<screen>` with a JSON object in `cells[0]`. |
| Route / level | The approval chain resolved for a request: a list of approvers; `level` is who decides next. |
| Forcefully Approved | HR approved out of turn; closes the request. |
| Role Template | A named set of permissions given to an employee (Manager, User, SystemAdmin, HREntityCordinator, ADMIN, FirstlineHR, AccountsHead, ENTITYHEAD and four fixed ones). `employees.role_name`. |
| Login role | `users.role`: super_admin, hr_admin, finance, developer, employee. Derived from the template's permissions. |
| Permission | A string `verb:resource`, e.g. `approve:request`. Verbs: read, write, delete, approve. |
| ListRecord / catalog / constant | Generic rows for the "Manage ..." lists. Screen prefixes: `constant-<id>`, `catalog-<id>`, `org-<id>`, `payroll-<id>`, `req:<screen>`. |
| SettingValue | Key/value settings per screen, e.g. `payroll-setup:<name>`, `attendance-general`, `approval-chains`, `biometric`. |
| Payroll setup | A named payroll configuration (basic %, allowances, tax slabs, pay schedule). Settings screen `payroll-setup:<name>`. |
| Payslip | One employee, one month, type `Salary` or `FnF` (final settlement). Table `payslips`. |
| Salary setup | An employee's monthly gross, payroll setup and bank details. Table `employee_salaries`. |
| Bank advice / IBFT file | The CSV uploaded to UBL to pay salaries. Built by `services/bank_advice.py`. |
| Final disbursement workbook | FlowHCM's Payroll Summary export with bank and Processing Entity columns and "Processed on" status. Import kind `payroll-disbursement`. |
| Pay cycle | 26th to 25th per the questionnaire; the engine still runs calendar months (see [13-known-issues.md](13-known-issues.md)). |
| FnF | Full and final settlement payslip on exit. |
| Clearance | Exit sign-offs routed through a Clearance Template. |
| Cooling-off | Months before a former employee may be rehired, from the Resign Reason glossary. |
| ESS | Employee self-service dashboard. |
| CNIC | Pakistani national identity number, 13 digits. `employees.cnic`. |
| EOBI | Employees' Old-Age Benefits Institution deduction. |
| PF / VPS | Provident Fund / Voluntary Pension Scheme (Fund Management). |
| Device key | Secret header `X-Device-Key` for pushing punches to `/attendance/device-punches`. Setting screen `biometric`, field `deviceKey`. |
| Upload template | The sample .xlsx of an Upload Excel screen, defined in `backend/app/data/upload_templates.json`. |
| Legacy import | Rows created by `scripts/import_xlsx.py`; `created_by` = "Legacy import". |
| Scratchpad | My temporary scripts during this chat (`D:\AI_CACHE\temp\claude\...`). Not part of the project. |

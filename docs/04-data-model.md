# 04. Data model

Read this when: you add or query a table, write a migration, or need to know what a JSON column holds.
Skip it when: you work only in the frontend against existing endpoints.

Source: `backend/app/models/*.py` (26 models) and `backend/app/db/base.py`. Every model except `AuditLog` has `created_at` and `updated_at` (`DateTime`, server default `now()`, `updated_at` also `onupdate now()`) from `TimestampMixin`. Every `id` is `Integer` primary key. Notation: `*` unique, `#` indexed, `?` nullable, `FK->table(ondelete)`.

## identity.py

### employees
| Column | Type | Notes |
| --- | --- | --- |
| code | String(30) *# | Employee code, e.g. `21-10-1420`. Generated for new employees |
| punch | String(30) | Biometric punch code, default "" |
| name | String(160) # | |
| cnic | String(30) | 13 digits, checked unique on save; hidden without `read:sensitive` |
| emirates_id | String(30) | hidden without `read:sensitive` |
| username | String(190) | login email shown as User Name |
| account_status | String(20) # | `Active` / `Inactive`, default Active |
| is_deleted | Boolean # | Employee List > Delete (migration f7b3d0e5c8a2). True = hidden from every ORM query together with the rows that belong to the employee (`services/employee_delete.py`); the code becomes `<code>~<id>` and the original is kept in `profile._deleted` |
| employment_status | String(30) | Permanent, Probation, Contractual, Part time, Notice Period; default Permanent |
| country, province, city, area | String(60) | |
| station, sub_department, employee_group, division, vendor | String(120) | employee_group = the entity |
| department_id | FK->departments(SET NULL) #? | relationship `department` |
| designation | String(160) | |
| grade | String(60) | |
| joining_date, birthday, anniversary | String(20) | ISO text, not Date |
| role_name | String(60) | Role Template name, default "Employee" |
| manual_attendance, web_attendance | Boolean | defaults False, True |
| reports_to | String(160) | "Name (code)" of the line manager |
| created_by, modified_by | String(160) | who made and last changed the record (migration b7d3e9a4c1f2) |
| profile | JSON ? | 74-field template profile: MobileNo, FatherName, AccountNo, Bank, ProcessingEntity, `_photo`, `_documents`, `_education` (institute, field, majors ...), `_work_history` (experience, ...Sel markers), `_assets` (addedOn, modifiedOn), `_salary`, `_watch` (Whitelist/Blacklist), `_rehireOf`, `_rehiredAs`, PreviousCode, ConfirmationDate, LeavingDate ... Returned only by the detail endpoint to `read:sensitive` |

### departments
`name` String(120) *, `code` String(30), `station` String(120), `is_active` Boolean (True), `head` String(160), `description` Text ?, `created_by`, `modified_by` String(160). Relationship `employees`.

### users
`email` String(190) *#, `full_name` String(160), `password_hash` String(255) (bcrypt), `role` String(30) (`super_admin` / `hr_admin` / `finance` / `developer` / `employee`, default employee), `is_active` Boolean, `employee_id` FK->employees(SET NULL) ?, `token_version` Integer (default 0; carried by every sign-in token as `tv`; Sign Out, a deactivation and a change of role add one, which ends the tokens issued before; migration `a8c4e1f6d9b3`). Relationship `employee` (one way).

### audit_logs (no TimestampMixin)
`user_id` FK->users(SET NULL) #?, `action` String(40) (create, update, delete, login, upload, device_sync, reset ...), `resource` String(60) #, `resource_id` String(60), `detail` JSON ?, `created_at` DateTime. Written by `services/audit.record` on every API write.

## access.py (migration a1c4e8f2b9d0, 2026-10-24)

### role_templates
`name` String(120) *, `permissions` JSON (`["read:employee", ...]` or `["*"]`), `created_by`, `modified_by`. Only templates that were created or edited on the Employee Role screen have a row; built-ins without a row use `services/access.default_permissions`.

### employee_permissions
`employee_id` FK->employees(CASCADE) *#, `granted` JSON list, `revoked` JSON list, `entities` JSON list (nullable; the Employee Groups the login is limited to, empty or null = All Entities; migration f2b7c3d8e5a6), `modified_by`. Grants hold only permissions the template lacks; revocations only ones it has.

## attendance.py

### device_punches  (migration `c8e4f0b5d2a3`)
Raw punches read from a device or uploaded: employee punch code, `punched_at`, `device` name, `state` (`in`, `out`, `break` or empty; migration `a3c8d1e6f9b2`); read by Machine Logs, Location Detail and Location Wise Activity (with an `attendance_days` fallback when empty).

### attendance_days  (unique `uq_attendance_day` employee_id+day)
`employee_id` FK->employees(CASCADE) #, `day` Date #, `date_in` Date ?, `time_in` String(5) "HH:MM", `date_out` Date ? (next day for night shifts), `time_out` String(5), `status` String(40) (Present, Absent, Missing Attendance, Leave, Half Day Leave, Holiday, Present On Holiday, Missing Att On Holiday, Gazetted Holiday ...), `flags` JSON ? (["Late", "Early"]), `source` String(20) (`device`, `upload`, `amend`, `request`, `app`), `modified_by`.

### shift_overrides  (unique `uq_shift_override_day` employee_id+day)
`employee_id` FK->employees(CASCADE) #, `day` Date #, `shift` String(120) (shift name or `OFF`), `modified_by`.

### schedule_templates  (unique `uq_schedule_template_month` name+year+month)
`name` String(120), `year` Integer #, `month` Integer #, `days` JSON `{"1": "0900 PM 0600 AM", "5": "OFF", ...}` (missing day = no shift), `created_by`, `modified_by`.

### attendance_reposts
`from_day`, `to_day` Date, `employees` Integer (count), `reposted_by` String(190).

## staffing.py (imported point-in-time reports)

Shared mixin `_EmployeeSnapshot`: `employee_code` String(30) #, `employee_id` FK->employees(SET NULL) #?, `employee_name` String(160), `station`, `department`, `employee_group` String(120), `designation` String(160), `source` String(60) # (import batch, e.g. `work-schedule:2026-09`, `attendance-detail:2026-09`, `app`).

- **leave_quotas**: `leave_type` String(60) #, `quota_start`, `quota_end` Date ?, Numeric(8,2): `compensatory`, `allowed`, `carried_over`, `taken`, `club_sandwich`, `penalty`, `pending`, `remaining`.
- **leave_balances**: `grade` String(60), `period_year` #, `period_month` #, `figures` JSON keyed by the report's column titles.
- **work_schedules**: `schedule_name` String(120) (matches `schedule_templates.name` for the same year/month, no FK), `month` #, `year` #. One row per employee per month is the rule the engine assumes (`attendance.plan`).

## payroll.py

### employee_salaries
`employee_id` FK->employees(CASCADE) *#, `payroll_setup` String(120) #, `salary_type` String(30) (Monthly Salary / Hourly Salary / Daily Salary), `monthly_gross` Numeric(14,2), `details` JSON ? (overtime rates, paymentMethod, bank, branchCode, accountNo, accountTitle, employerBank, employerBranch, employerAccountNo, employerTitle, processingEntity fallback), `modified_by`.

### payslips  (unique `uq_payslip_month` employee_id+year+month+payslip_type)
`employee_id` FK->employees(CASCADE) #, `year` #, `month` #, `payroll_setup` String(120), `payslip_period` String(30) ("Monthly Payslip"), `payslip_type` String(30) (`Salary` / `FnF`), Numeric(14,2): `gross`, `additions`, `deductions`, `tax`, `net`; `lines` JSON ? `{"earnings": [[label, amount]], "additions": [...], "deductions": [...], "employer": [...], "attendance": {paid_days, absent, lwop, penalty}, "loan": {...}, "disbursement": {entity, status, method, date}}`; `status` String(20) # (Pending, Approved, Rejected), `held` Boolean, `disbursed` Boolean, `approvals` JSON ?, `created_by`.

## workflow.py


### payslip_disbursements
Disbursement ledger: `payslip_id` (plain number, no FK, survives unsave), `employee_id` FK, `year`, `month`, `payslip_type`, `action` (Disbursed / Reversed), `amount` (net then), `by_name`, `remark`, timestamps. One row per disburse and per reversal; `payslips.disbursed` is the current state.

### list_records
`screen` String(80) #, `cells` JSON list, `status` String(30) # (Active / Inactive / ""), `is_deleted` Boolean (soft delete), `created_by`, `modified_by`. Screen families: `constant-<id>` (Organization > Constant), `catalog-<id>` (Shift Plan `catalog-shift`, leave types `catalog-leave-type`, penalty rules `catalog-attendance-penalty-rule`, letter templates `catalog-letter-template`, positions `catalog-position`, payroll setups `catalog-payroll-setup`), `org-<id>` (`org-biometric-device`, `org-employee-geo`, `org-system-config`), `payroll-<id>` (recurring allowances/deductions, fund, distribution), `gazettedHolidays`, `project`, `RoleTemplates` (older template names), `req:<screen>` (every request).

### setting_values  (unique `uq_setting_screen_field` screen+field)
`screen` String(80) #, `field` String(160), `value` Text. Screens: `payroll-setup:<name>`, `attendance-general` (lateGraceMinutes, earlyGraceMinutes), `approval-chains`, `biometric` (deviceKey), `EmployeeFieldMandatory`, `company-settings`, module settings.

### announcements
`title` String(200), `kind` String(40) (News), `description` Text, `start_date`, `end_date` String(20), `audience` JSON ?, `exempted` JSON ?, `file_name` String(255), `added_by`.

### polls / poll_votes
polls: `title`, `question` String(500), `start_date`, `ends_on` String(20), `status` String(20) # (Open/Closed), `options` JSON ?, `audience` JSON ? (empty = everybody), `added_by`. poll_votes (unique poll_id+user_id): `poll_id` FK->polls(CASCADE), `user_id` FK->users(CASCADE), `option` String(200).

### attendance_requests / leave_requests (typed legacy request tables)
attendance_requests: `employee_id` FK #, `request_date` String(20) #, `change_type` String(60), `attendance_type` String(60), `reason` Text, `status` # (Pending), `added_by`. leave_requests: `employee_id` FK #, `leave_type` String(60), `from_date`, `to_date` String(20), `reason` Text, `status` #. Most request screens use `list_records` `req:*` instead; these two tables back `/attendance-requests` and `/leave-requests`.

### notifications
`user_id` FK->users(CASCADE) #, `title` String(200), `body` String(500), `kind` String(30) (request / decision / announcement / payslip / info), `screen` String(80), `ref_id` Integer ?, `audience` String(20) (approver / requester), `is_read` Boolean #.

### letters
`ref_no` String(40) *#, `employee_id` FK->employees(CASCADE) #, `kind` String(80) #, `subject` String(300), `body` Text, `fields` JSON ?, `status` String(20) # (Draft / Issued / Cancelled), `source` String(20) (hr / request / auto), `request_id` Integer ?, `created_by`, `issued_by`, `issued_at` DateTime ?, `note` String(500).

### tickets / ticket_comments
tickets: `ref_no` String(40) *# (`HD-<year>-NNNN`), `employee_id` FK(SET NULL) #?, `raised_by_id` FK->users(CASCADE) #, `category` String(60) #, `subject` String(200), `description` Text, `priority` String(20) #, `status` String(20) # (Open / In Progress / Resolved / Closed), `confidential` Boolean, `assigned_to_id` FK->users(SET NULL) ?, `resolution` Text, `resolved_at`, `closed_at` DateTime ?. ticket_comments: `ticket_id` FK->tickets(CASCADE) #, `user_id` FK->users(SET NULL) ?, `author` String(160), `body` Text, `internal` Boolean.

## chat.py (migration d9f5a1c6e3b4, 2026-10-27)
### chat_sessions
`user_id` FK->users(CASCADE) unique #, `state` JSON (recent messages, the request being collected, the action waiting for confirmation, ids of sent messages, a `touched` time) + timestamps. One row per login; deleted after `CHAT_RETENTION_HOURS` (24) or by New Chat. Written only by `services/chat_agent.py`.

## system_log.py (migration e1a6b2c7d4f5, 2026-10-28)
### system_logs
`created_at` DateTime #, `user_id` FK->users(SET NULL) (index with `action`), `user_name` String(190) (the e-mail for a failed sign-in), `action` String(40) (Login, Login Failed, Logout, Create, Update, Delete, Approve, View), `log_type` String(30) # (LoginLogout, Insert, Update, Delete, View, ReportView, DashboardView), `module` String(60) #, `detail` String(255) (`POST /leave-requests`), `ip_address` String(64), `screen_resolution` String(20). Never updated; the employee details on the screen are read from the person's record when it is opened. No retention yet (see 13-known-issues).

## Constraints and conventions

- Deleting an employee is a soft action (`account_status = Inactive`); child rows cascade only on a real delete.
- Dates in employees, announcements, polls and the two typed request tables are ISO strings, not `Date`; the attendance, payroll and staffing tables use real `Date`/`Numeric`.
- FK columns without an index: `users.employee_id`, `tickets.assigned_to_id`, `ticket_comments.user_id`.
- Migrations: 16 files in `backend/alembic/versions`, additive. Latest: `20261028_f2b7c3d8e5a6_entity_rights.py` (not yet run on the live database: run `alembic upgrade head`; `20261028_e1a6b2c7d4f5_system_logs.py` before it is also pending).

## Entity diagram

```mermaid
erDiagram
  departments ||--o{ employees : has
  employees ||--o| users : login
  employees ||--o| employee_salaries : salary
  employees ||--o{ payslips : months
  employees ||--o{ attendance_days : days
  employees ||--o{ shift_overrides : overrides
  employees ||--o{ work_schedules : month_plan
  schedule_templates ||--o{ work_schedules : named_by
  employees ||--o| employee_permissions : own_permissions
  role_templates ||--o{ employees : role_name
  employees ||--o{ letters : issued
  users ||--o{ tickets : raised
  tickets ||--o{ ticket_comments : thread
  users ||--o{ notifications : bell
  polls ||--o{ poll_votes : votes
  users ||--o{ audit_logs : did
```

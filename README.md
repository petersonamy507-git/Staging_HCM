# InovioHCM

A human-capital-management web application modelled on the FlowHCM "Basecamp" product.

- **Frontend:** React 19 + TypeScript + Vite (`src/`)
- **Backend:** Python FastAPI, SQLAlchemy 2, Alembic, Pydantic 2 (`backend/`)
- **Database:** MySQL 8, database name `InovioHCM` (utf8mb4)

The sections "Implementation status" and "Known limitations" describe what is and is not connected to the backend. Read them before relying on a screen.

## Implementation status

| Area | State |
| --- | --- |
| Authentication (login, session restore, change password, admin password reset) | Backed by FastAPI + MySQL |
| Roles and permissions (`super_admin`, `hr_admin`, `finance`, `developer`, `employee`) | Enforced in the API; menus hide what a role cannot open |
| Department (add, edit, activate/inactivate) | Backed by FastAPI + MySQL |
| Organization > Constant (46 "Manage …" catalogs: add, edit, InActive/Active, CSV import, dependent selects) | Backed by FastAPI + MySQL |
| Catalog list screens (holidays, projects and similar, via `/records/{screen}`), including Edit | Backed by FastAPI + MySQL |
| Settings screens (via `/settings/{screen}`) | Backed by FastAPI + MySQL |
| Audit log (written on every API write, readable at `/audit-logs`) | Backed by FastAPI + MySQL |
| Employee > Employee List (filters, paging, six-tab Add/Edit form with 74 profile fields, View Employee, Dependant Information, Export Data, Upload Excel (Employee tab), Send Credentials / Generate Link (one-time password setup links), Re-Hire, Inactive/Blacklist) | Backed by FastAPI + MySQL; loads every employee after sign-in |
| Employee > Profile Request, Transfer, Info Request, Resignation, Additional Info Request, Suggestions, Employee Approvals | Backed by FastAPI + MySQL through `/requests/{screen}`; approving a request applies it (new employee, transfer, changed fields, notice period) |
| Employee > Employee Role (assign template, copy role, create template), Amend Employee Department | Backed by FastAPI + MySQL; change the employee's role template / department |
| Employee > Employee Setting (Info Approval Settings, Field Mandatory Settings with history, Suggestion Category, Additional Info Settings with history, General Employee Setting approval flow) | Backed by FastAPI + MySQL; Field Mandatory Settings is enforced in the employee form, the others are stored only |
| Leave Settings > Employee Leave Quota / Opening leave Balance | Read-only, server-paged views of imported data (HR roles only) |
| Attendance > Amend Attendance, Amend Employee Shift, Schedule (week editor, employees, copy month, unscheduled upload), Attendance Close summary grid, Attendance Repost | Backed by FastAPI + MySQL (`attendance_days`, `shift_overrides`, `schedule_templates`, `work_schedules`, `attendance_reposts`); HR roles only |
| Attendance: Attendance Request, Exemption Request, Work Sheet, Shift Request, Attendance Close, Shift Transfer Request, Attendance Approvals, Shift Transfer Approval | Backed by FastAPI + MySQL through `/requests/{screen}` with multi-level approval routing; Excel (CSV) upload for attendance requests and work sheets |
| Attendance Settings (Shift Plan, Exemption/Attendance Reason Type, Penalty Rule, Flags Exemption, General Attendance Setting) | Backed by FastAPI + MySQL; the forwarding chains drive request routing |
| Leave: Leave Request (working days, balance check, leave summary), Compensation Request, Leave Approvals, Leave Settings (Leave Type with per-type approval chain, Leave Reason Type, Compensatory Leave, General Leave Settings) | Backed by FastAPI + MySQL |
| Announcements and polls | API and tests exist; the UI pages still use local React state |
| Dashboards: ESS (own attendance month, sign in/out, leave balance, pending requests, payslips, news, polls), Attendance, Payroll, Employee Matrix, Organogram | Backed by FastAPI + MySQL (`/api/v1/dashboard/*`) with SVG charts; Attendance, Payroll and Matrix are HR views (payroll cards also need the payroll permission) |
| Recruitment and Trend dashboards | Empty placeholders (no screenshots, no data) |
| Notifications (bell with unread count, request/decision/announcement/payslip/letter/help desk events, optional SMTP email copies) | Backed by FastAPI + MySQL |
| Letters (16 editable templates, issue/draft/cancel, employee letter requests, automatic confirmation letter, print) | Backed by FastAPI + MySQL |
| Help Desk (raise an issue, confidential grievances, thread, HR queue with overdue flags) | Backed by FastAPI + MySQL |
| Employee > Data Quality (21 checks, CNIC/mobile validation on save) | Backed by FastAPI + MySQL |
| Excel uploads: server-read .xlsx/.csv, downloadable templates, Employee Specific, Rehire, Assets, Dependants, Education, Work History, department list | Backed by FastAPI + MySQL |
| Biometric punches (device key push endpoint, log-file upload) | Backed by FastAPI + MySQL |
| Payroll: Payroll Setup (11 tabs per payroll setup), Salary Setup, Process Payroll, Payslip Approvals, Payroll Approvals, Process Salary Distribution, Fund Management, Payroll Settings (11 lists + General Payroll Setting approval chains) and the 16 payroll request screens | Backed by FastAPI + MySQL (`employee_salaries`, `payslips`, `payroll-setup:*` settings, `payroll-*` records); salaries and payslips need the payroll permission (HR roles) |
| Employee Separation: Employee Exit, Employee Clearance, Exit Interview, Final Settlement, E Separation Approvals, E. Separation Settings (Clearance Template, Questionnaire Category, Exit Interview Template, General Setting) | Backed by FastAPI + MySQL through `/requests/*`, `/separation/*` and FnF payslips; HR roles settle and disburse |
| Reports: 111 reports in 5 groups (HR, Attendance, Leave, Payroll, E.Separation), each with its own filter form, toggles and "Additional Report Fields" from the screenshots; 93 return data, 18 say why they cannot | Backed by FastAPI + MySQL (`GET /api/v1/reports/{id}`); HR roles only, payroll reports also need the payroll permission |
| Recruitment and other modules | UI only, not implemented in the backend (see `docs/PROJECT_FLOW.md` for the phase plan) |

The business rules the system follows, the employee lifecycle and the open points are in [docs/PROJECT_FLOW.md](docs/PROJECT_FLOW.md).

## Prerequisites

- Node.js 20+ and npm
- Python 3.11+ (developed on 3.13)
- MySQL 8.0 running locally

## Local setup

All commands run from the repository root in PowerShell.

### 1. Backend environment

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env`. Generate a JWT secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. `.env` is git-ignored; never commit it.

### 2. Create the database and application account

`scripts/init_db.py` creates the `InovioHCM` database if it does not exist and a dedicated least-privilege account that can only reach that database. It never drops anything. The MySQL administrator credentials are read from your shell for this one command and are not stored:

```powershell
$env:MYSQL_ADMIN_USER = "root"
$env:MYSQL_ADMIN_PASSWORD = Read-Host "MySQL admin password"
.\.venv\Scripts\python.exe scripts\init_db.py
Remove-Item Env:MYSQL_ADMIN_PASSWORD
```

Put the generated application password in `DB_PASSWORD` in `.env`. The application itself connects only as `DB_USER`.

### 3. Apply migrations and seed

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts\seed.py
```

`seed.py` is idempotent. It adds missing departments, sample employees, announcements, polls and catalog rows, and it creates the first super administrator from `SEED_ADMIN_*`. Existing rows are not overwritten. The sample data is fictional.

### Importing FlowHCM Excel exports

`scripts\import_xlsx.py` loads the employee template workbooks (active and inactive) and the Leave Quota, Leave Balance and Work Schedule report exports straight into MySQL. The layout of each file is detected automatically:

```powershell
.\.venv\Scripts\python.exe scripts\import_xlsx.py <file.xlsx> [<file.xlsx> ...] --dry-run   # rolls back, prints counts
.\.venv\Scripts\python.exe scripts\import_xlsx.py <file.xlsx> [<file.xlsx> ...]
```

Employees are upserted by employee code. Missing departments and name-only constants (grade, division, designation, ...) are added. The report files replace only the rows that carry the same `source` label (for example `leave-quota:2026`), so re-running is safe. Output is counts only. The workbooks contain personal data (CNIC, bank accounts, passports): keep them out of the repository. Fields without a column of their own are stored in `employees.profile` and are returned only to roles holding `read:sensitive`.

The same script reads the payroll and attendance reports of the previous system (employees must be loaded first; payroll and attendance files can be given together and are loaded in the order below):

| Workbook | Loaded as |
| --- | --- |
| Payroll Summary | One approved payslip per employee and month, every deduction column kept as a payslip line |
| Salary Sheet | Each employee's monthly salary, payment method and bank details; attendance days, worked hours and the earned basic on that month's payslip. A payroll setup is created for an employee group that has none |
| Salary Change | Approved salary-change requests (history); the latest change becomes the current salary |
| Attendance Detail | Punches, the day-by-day shifts (new shifts are added to the Shift Plan, one schedule template per pattern), approved leave days as leave requests, and the early-leaving grace the report used (15 minutes, only when none is saved) |
| Payroll Comparison | Not loaded: its totals are checked against the payslips and the differences printed |

Payslips made by a payroll run, and attendance days corrected by hand, are never replaced. Loading a file again refreshes only what the same import created.

### 4. Run

Backend (terminal 1):

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend (terminal 2, repository root):

```powershell
npm install
npm run dev
```

Open http://localhost:5173/. The Vite dev server proxies `/api` and `/health` to the backend (`VITE_BACKEND_URL`, default `http://127.0.0.1:8000`). Sign in with the seeded administrator.

- Interactive API docs: http://127.0.0.1:8000/docs (OpenAPI JSON at `/openapi.json`)
- Health check (verifies the database connection): http://127.0.0.1:8000/health

## Tests and checks

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend -q     # backend, uses in-memory SQLite
npx tsc --noEmit                                              # frontend type check
cd backend; .\.venv\Scripts\python.exe -m alembic check       # models match the migrated MySQL schema
```

Backend tests cover authentication, role permissions, ownership rules, departments, employees, announcements, polls, attendance and leave workflows, employee requests (ownership, no forged requester/status, approve/reject/cancel rules), generic records, settings, the Excel import/export, password setup links, and the audit log. The tests run on SQLite, so MySQL-specific behaviour (for example server defaults in migrations) is verified separately with `alembic upgrade head` and `alembic check` against MySQL.

## Environment variables

| Variable | Purpose |
| --- | --- |
| `APP_NAME`, `APP_ENV`, `DEBUG` | Application name, `development`/`staging`/`production`, debug flag |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | MySQL connection for the application account |
| `DATABASE_URL` | Optional full SQLAlchemy URL that overrides the `DB_*` values (used by tests) |
| `JWT_SECRET` | Token signing key, at least 32 random characters |
| `ACCESS_TOKEN_MINUTES` | Token lifetime (default 60); "Remember me" uses `REMEMBER_TOKEN_DAYS` (default 30) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`, `APP_URL` | Optional email copies of notifications; empty `SMTP_HOST` turns email off |
| `CORS_ORIGINS` | Comma-separated allowed browser origins |
| `SEED_ADMIN_EMAIL`, `SEED_ADMIN_NAME`, `SEED_ADMIN_PASSWORD` | Read only by `scripts/seed.py` for the first super administrator |
| `MYSQL_ADMIN_USER`, `MYSQL_ADMIN_PASSWORD` | Read only by `scripts/init_db.py`; set them in the shell, not in `.env` |
| `VITE_BACKEND_URL` | Frontend dev/preview proxy target |

## Roles

| Role | Access |
| --- | --- |
| `super_admin` | Everything, including user management and granting the developer role |
| `hr_admin` | Read/write/approve for HR data; no user administration |
| `developer` | Read-only access, including users and the audit log. Granted only by a super administrator |
| `finance` | Salary data, payroll reports and dashboard, payslip approval and disbursement; otherwise an employee's rights |
| `employee` | Reads shared data (CNIC, Emirates ID and the personal profile are hidden); creates and sees only their own attendance, leave and employee requests (`/requests/*`) and may cancel their own pending request |

Permissions are strings of the form `verb:resource`, defined in `backend/app/core/permissions.py`.

## Database migrations

- Migrations live in `backend/alembic/versions` and are additive and incremental. The application never runs migrations at startup.
- Create one after changing a model: `alembic revision --autogenerate -m "describe change"`. Review the generated file before applying it.
- Apply: `alembic upgrade head`. Inspect: `alembic current`, `alembic history`.
- Roll back one step: `alembic downgrade -1`. Downgrades that drop columns lose that column's data, so back up first.
- Never drop and recreate the database to initialise it. `init_db.py` and `seed.py` are written to leave existing data untouched.

## Backup and rollback

Back up before any production migration:

```powershell
mysqldump --single-transaction --routines --default-character-set=utf8mb4 -u <admin_user> -p InovioHCM > backups\InovioHCM-<date>.sql
```

`backups/` is git-ignored. To roll back a release: stop the application, run `alembic downgrade <previous_revision>` for schema-only changes, or restore the dump into the database if data changed, then deploy the previous application version. Test the restore procedure on a copy before you need it.

## Deployment to AWS (guidance)

No AWS environment was available while building this project, so nothing below has been deployed or tested. Treat it as a checklist.

1. **Database:** Amazon RDS for MySQL 8, utf8mb4, automated backups on, encryption at rest, in private subnets. Its security group allows port 3306 only from the application's security group. Do not expose MySQL to the internet.
2. **Secrets:** store `DB_PASSWORD`, `JWT_SECRET` and similar values in AWS Secrets Manager or SSM Parameter Store and inject them as environment variables. Use separate databases, accounts and secrets for local, staging and production.
3. **Application:** run `uvicorn app.main:app` (behind gunicorn or a process manager) on EC2/ECS with `APP_ENV=production` and `DEBUG=false`. Set `CORS_ORIGINS` to the real frontend origin only.
4. **Frontend:** `npm run build`, then serve `dist/` from S3 + CloudFront or from nginx, and route `/api` to the backend.
5. **TLS:** terminate HTTPS at an ALB or CloudFront; redirect HTTP to HTTPS.
6. **Release order:** back up, then `alembic upgrade head` from a one-off task, then start the new application version, then check `/health`.
7. **Do not run `seed.py` against production** unless you intend to create the first administrator, and then change that password immediately.

## Project layout

```
backend/
  app/            FastAPI app (api, core, db, models, schemas, services)
  alembic/        migrations
  scripts/        init_db.py, seed.py, import_xlsx.py
  seed/           fictional sample data
  tests/          pytest suite
src/              React frontend
docs/FlowHCM-Manual/   reference manuals and screenshots
```

## Known limitations

- Only the areas marked "Backed by FastAPI + MySQL" above persist data on the server. Other screens keep data in browser memory and reset on reload.
- Email is optional (see `SMTP_*`); there is no SMS service. Password recovery is administrator-only (`/users/{id}/reset-password`) or through a password-setup link from Employee List > Generate Link.
- Sign-in is locked for 15 minutes after 5 wrong passwords for the same address (kept in memory, so it resets when the server restarts). New passwords need 8+ characters with a letter and a number. There is no structured logging configuration beyond the defaults.
- Generic catalog lists load every page of their records, and new rows are appended at the end.
- Upload Excel accepts .xlsx and .csv (read by the server); every upload screen has a downloadable sample template that matches the supplied Excel templates. Constant: the Job Description box is a plain text area, not a rich-text editor.
- Employee codes are generated for new employees; set a prefix under Employee > Employee Setting. A rehired person gets a new code and keeps the old record as history. Excel rehire uploads do the same.
- Separation reasons come from the company's glossary (Organization > Constant > Manage Resign Type). Load or refresh it with `separation_policy.seed` (it runs as part of `scripts/seed.py`). Reasons added later through the constant screen count as long as they have a category.
- Imported data: Leave Quota, Opening leave Balance (the monthly Leave Balance Report) and Schedule are read-only views (no add/edit/upload in the UI; use `import_xlsx.py`). Schedule lists scheduled employees only; there is no "UnScheduled Employees" tab. Employee attendance, requests and the dashboard still use sample data, so figures there do not match the imported employees.
- The reference screenshot document (`FlowHCM All Module Screenshot.docx`, 1,325 images across about 70 screens) was compared field by field for Organization > Constant, the whole Employee module (Employee List and its form, view, dependants, export/upload and password links; Profile Request, Transfer, Role, Info Request, Resignation, Additional Info Request, Suggestions, Approvals, Amend Department, Employee Settings) and the screens it flags as defective. Attendance, Leave, Payroll, Reports and Employee Separation were mapped by heading only; their list and settings screens come from the earlier capture in `src/data/workScreens.json` and still need a field-by-field pass.
- Approval routing: chains saved on Attendance Settings, Leave Type and General Leave Settings route requests level by level (reporting line manager up to layer 4, department head, or a named employee). Station, division and sub-department heads have no field in the data model yet, so those levels fall to HR. The chains saved under Employee Setting are still not used, and Employee Info Approval Settings (Enable / On Approval) are stored only. An HR approval out of turn closes a request as "Forcefully Approved".
- Leave days count Monday to Friday minus the gazetted holidays; there is no per-employee work schedule in the calculation yet. Balances combine the imported Employee Leave Quota with the leave requests filed here.
- Attendance data: punches come from Amend Attendance, the Attendance Register upload, approved attendance requests, or a biometric device (device-key push or log upload); a night-shift punch belongs to the calendar day it happened on. A day's shift is its override, else the employee's schedule for the month, else none (Monday to Friday then count as working days). Flags computed: Late (after the 30-minute grace, configurable) and Early; Break Error, Short Day, Absent For Short Time, Half Day and Quarter Day Leave are listed in the Type filter but not computed yet, and Sandwich/Club days and Special Holidays are always 0. Penalties follow the Attendance Penalty Rule list. Approving an attendance request writes its punches, a shift request sets the day's shift, and a swap exchanges the two employees' shifts for the range.
- Not built yet from the Attendance screenshots: the Irregular Attendance Requests page. Approvers and employees are notified in the app (and by email when SMTP is set). Request attachments keep the file name only (the file is not stored).
- Employee Upload Excel: Employee, Employee Specific, Rehire, Assets, Dependants, Education and Work History are processed. Document and photo files are not stored (document rows keep metadata). Send Credentials / Generate Link create one-time setup links that you copy; email is not sent for them.
- The "not working" notes in that document (Constant Edit/Action menus, empty Competency panes, Attendance Request View/Download) describe the reference application's behaviour. This project implements working versions.
- Reference screens were captured earlier (`src/data/workScreens.json`); this project does not call the reference application for data.
- Payroll calculation (`backend/app/services/payroll.py`): calendar-month payroll; gross from Salary Setup, basic and allowance breakup from Payslip Items, recurring allowances/deductions, setup deduction lines (EOBI), PF/VPS shares from Fund Management, approved allowance, bonus, commission, reimbursement (Include in Payslip), overtime (hours x hourly rate x Times Per Hour Salary), leave encashment, deduction, advance salary and loan instalments, absence/LWOP/penalty days when "Apply Auto Deduction for Absence" is Yes, held salary, and tax = annual slab tax of (12 x gross + taxable extras) / 12 less tax adjustments of the month. Not applied yet: the Month Start Day (pay periods other than the calendar month), weekly/bi-weekly schedules, hourly/daily salary types, overtime slabs, attendance-flag auto deductions, pre-joining/post-leaving proration, loan adjustments, VPS/PF policy options, gratuity on final settlement, forex conversion and opening tax. Payslip approval is a single HR step (only "Auto Approved" of the Employee Payslips chain is used). "Update TaxSlabs" loads the 2025-26 salaried slabs; check them against the current law. Leave Encashment and Bonus take one employee per request (the reference allows bulk); Reimbursement takes one line. Payroll setups can be added and removed but not renamed. Budgeted Loan and Piece Unit are not in the screenshots and were removed from the menu. Send Payslip Email is not offered (no email service).
- Separation flow: an exit request is approved on submission (the reference shows no approval step for it). It creates a clearance request (when IsClearance = Yes) routed through the chosen Clearance Template, and an exit interview (when Exit Interview = Yes). The Clearance Template select on the exit form is an addition (the screenshots do not show how a template is chosen). "Send Approval At Same Time (Clearance)" makes every level approve in any order. Final Settlement is a payslip of type FnF: salary pro-rated by calendar days to the leaving date, that month's additions and deductions, tax pro-rated, plus gratuity when the payroll setup has it on (months of service x basic x percentage / 12); it is approved per the Final Settlement approval chain (Auto Approved by default), and disbursing it makes the employee Inactive and disables their login (never a super administrator) unless the exit says otherwise. Exit interview evaluations (Excellent, Good, Satisfactory, Poor) and the Map Category question prefix are my additions. Not built: the Excel upload for a settlement, notice-period shortfall and leave encashment in the settlement, and the four Employee Separation reports.
- Reports: the form of each report is generated from the screenshot transcription (`src/data/reportDefs.json`); the data comes from `backend/app/services/reports.py`, one provider per report id. Columns follow the reference where the data exists, but the layouts are plain tables: the reference's report-specific page layouts (ID cards, sectioned profile, per-employee blocks with page breaks, two-row headers, signature footers) and the Email button are not reproduced. Print opens the table in its own window (choose "Save as PDF" there) and Excel downloads a CSV. Not available, with the reason shown in the viewer: Employee Card, Employee Profile, Attendance Detail Swift, Break Details, Break Logs, Location Detail, Location Wise Activity, Machine Logs, Sandwich Deduction, Daily Wages (2), Manual Overtime Analysis, Overtime Payout, Payroll Comparison Cost Center Wise, Cheque Print, Social Security, Short/Excess Time and Tax Certificate. Employee History lists the changes recorded from now on (employee edits, Active/Blacklist flags, deactivation, salary) with their from/to values, one block per employee as in the reference; changes made before this tracking existed, and by Excel import, are not in it. Employee Statistics gives one row per station and year (or month): FirstDay Count is the net change on the first day, LastDay Count the net change over the period, Avg their average, Left the exits (approved Employee Exit requests or imported leaving dates); the meaning of the first two columns is inferred from the reference PDF. Several filters (Format, Font Size, Report Type, Cost Center, Shift, toggles such as page breaks and landscape) are accepted but do not change the output yet. Date ranges are limited to 62 days for day-level attendance reports.
- Dashboards: all numbers come from this application's own tables, so they stay small until attendance, payroll and exits are entered. Attendance Dashboard: one Day selector (Today/Yesterday) drives the day cards; Quick View statuses that are not calculated (Half Day, Short Day, Absent for short time, Quarter Day Leave) list nobody; "Exempted Absent" counts approved Absent exemptions; the Biometric Device card is empty (no devices); Auto Reminders list who lacks a salary, schedule or leave quota, is on probation, or was absent three days running. Payroll Dashboard: totals are net salary of non-rejected payslips (generated by Run Payroll); "High Salaries" cards rank by the highest single net salary, the "Wise" cards by total. Employee Matrix: gender comes from the employee profile, age from the birth date, exits from approved Employee Exit requests; the world map is not drawn. Organogram: built from "Employee Reports To"; "+" loads a person's direct reports, Expand loads up to six levels (300 people), PDF prints the chart; there is no image export. ESS: Sign In stamps the current time for today (employees with web attendance only); the first mark is the in time and later marks move the out time. Someone signed in today with no out time yet counts as present, not as a missing entry.
- No AWS deployment, load test or penetration test has been performed.

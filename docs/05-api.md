# 05. API

Read this when: you call or change an endpoint, or need to know which permission guards it.
Skip it when: you only change styles or copy.

All routes are under `/api/v1` (`backend/app/main.py`). Interactive docs: http://127.0.0.1:8000/docs. Auth is a Bearer JWT from `POST /auth/login`. `require("x")` means `Depends(require("x"))` from `backend/app/api/deps.py`; `current_user` means signed in. Pydantic bodies live in the router file unless noted (`schemas/hr.py`, `schemas/auth.py`). Errors: 401 not signed in, 403 `Missing permission <x>`, 404, 409 conflict, 422 `{detail, errors[{field, message, type}]}`, 500 "A database error occurred.".

`OrgFilter` (defined in `endpoints/attendance.py`, reused by payroll, separation, reports): query params `country, province, city, area, vendor, station, department, sub_department, employee_group, employee, code, name, inactive=false, division, grade, status, inactive_employees`; `""`, `--ALL--` or `ALL` means no filter.

## System and auth (`main.py`, `endpoints/auth.py`)
| Method | Path | Auth | Body / query | Returns |
| --- | --- | --- | --- | --- |
| GET | /health | none | | `{"status": "ok"}`, or 503 `{"status": "unavailable"}` when the database does not answer (runs SELECT 1; says nothing else) |
| POST | /auth/login | none | `{email, password, remember}` | `{access_token}`; 5 failures lock 15 min |
| POST | /auth/token | none | OAuth2 form | token (for /docs) |
| GET | /auth/me | current_user | | `UserOut + permissions[]` (effective permissions), `all_entities` (not limited to some entities) |
| POST | /auth/change-password | current_user | `{current_password, new_password}` | Message |
| POST | /auth/refresh | current_user | `{remember}` | `{access_token}`; a fresh token for an open session, also set as the session cookie |
| POST | /auth/forgot-password | none | `{email, origin}` | Message (same answer whether or not the email has a login); mails a 1-hour one-time reset link to an active `employee` login; 422 when email is not set up; 429 after 3 asks per hour per email / machine |
| POST | /auth/setup-password | none | `{token, new_password}` | Message; one-time setup link |
| GET | /users | read:user | | `UserOut[]` |
| POST | /users | write:user | `{email, full_name, password, role, employee_id}` | 201 UserOut |
| POST | /users/{id}/reset-password | write:user | `{new_password}` | Message |
| PATCH | /users/{id} | write:user | partial UserUpdate | UserOut |

## Roles and permissions (`endpoints/access.py`, prefix /access)
`_viewer` = read:access or approve:request; `_manager` = write:access.
| Method | Path | Auth | Body | Returns |
| --- | --- | --- | --- | --- |
| GET | /access/catalog | _viewer | | `{verbs[{verb,label}], groups[{name, resources[{key,label,about}]}], permissions[]}` |
| GET | /access/templates | _viewer | | `[{name, built_in, fixed, customised, permissions, employees}]` |
| POST | /access/templates | _manager | `{name, clone_of}` | 201 template; 409 duplicate; 403 cloning more than you hold |
| PUT | /access/templates/{name} | _manager | `{permissions[]}` | template; 422 fixed template or locking yourself out |
| DELETE | /access/templates/{name} | _manager | | 204; built-in resets, custom deleted; 409 while in use |
| GET | /access/employees/{employee_id} | _viewer | | `{employee_id, name, code, template, template_permissions, granted, revoked, effective, login_role, has_login, in_sync}` |
| PUT | /access/employees/{employee_id} | _manager | `{granted[], revoked[]}` | same view; only differences from the template are kept |
| POST | /access/employees/{employee_id}/apply | _manager | | same view; syncs the login role |
| GET | /access/entities | _viewer | | `{entities[], all_allowed}`: the Employee Groups that exist (a limited login sees only its own; `all_allowed` is false for it) |
| PUT | /access/employees/{employee_id}/entities | _manager | `{entities[]}` | same view with `entities[]` (empty = All Entities); 422 unknown entity; 403 a limited login giving All Entities or an entity it lacks; 404 an employee it cannot see |

## Organization and employees (`endpoints/org.py`)
| Method | Path | Auth | Body / query | Returns |
| --- | --- | --- | --- | --- |
| GET | /departments | read:department | | DepartmentOut[] |
| POST / PUT / DELETE | /departments[/{id}] | write / write / delete:department | DepartmentIn | 201 / 200 / 204 (409 on name or code clash; delete refused while employees remain) |
| GET | /employees | read:employee | `q, department_id, account_status, page, size` | Page[EmployeeOut] (no profile) |
| GET | /employees/{id} | read:employee | | EmployeeOut with `profile` for read:sensitive |
| POST | /employees | write:employee | EmployeeIn (+ `login_password`) | 201; code generated when empty; 422 for lettered codes, names with digits, lettered mobiles, under 18 |
| PUT | /employees/{id} | write:employee | EmployeeIn | 200; role template with edited permissions needs write:access |
| PATCH | /employees/{id}/flags | write:employee | `{account_status, watch}` | EmployeeOut |
| DELETE | /employees/{id} | delete:employee + All Entities | | 204. Soft delete: hidden everywhere, login switched off, rows kept (`services/employee_delete.py`). 403 for a login limited to entities or a target login with more access, 422 for your own record |
| GET | /employees/next-code | read:employee | | `{code}` |
| GET | /employees/former | write:employee or read:sensitive (no CNIC / phone without the latter) | `q` | rehire candidates |
| POST | /employees/{id}/rehire | write:employee | `{changes}` | 201 new EmployeeOut |
| GET | /employees/export | read:sensitive | `status, blank` | EmployeeTemplate.xlsx |
| POST | /employees/import | write:employee | file | counts |
| POST | /employees/import/{kind} | write:employee | file; kind in `specific, rehire, assets, dependants, education, history` | counts + problems |
| POST | /employees/password-links | write:employee | `{employee_ids}` | one-time setup links (72 h) as data for a file |
| POST | /employees/password-links/email | write:employee | `{employee_ids, origin}` | `{sent, skipped, email_enabled}`; 422 while SMTP_HOST is empty |
| GET / POST / PUT / DELETE | /positions[/{id}] | read / write / write / delete:department | PositionIn | headcount summary |
| GET / POST / PUT / DELETE | /announcements[/{id}] | read / write / write / delete:announcement | AnnouncementIn | |
| GET / POST / PUT / DELETE | /polls[/{id}] | read / write / write / delete:poll | PollIn | |
| POST | /polls/{id}/vote | read:poll | `{option}` | PollOut; revote replaces |
| PATCH | /polls/{id}/status | write:poll | `{status}` | PollOut |

## Generic records, settings, audit (`endpoints/workflow.py`)
| Method | Path | Auth | Body / query | Returns |
| --- | --- | --- | --- | --- |
| GET | /records/{screen} | current_user; read:record unless screen starts `constant-`/`catalog-` or is `project`; `payroll-*` needs read:payroll | `page, size` | Page[RecordOut `{id, cells, status, created_by, modified_by, created_at, updated_at}`] |
| POST | /records/{screen} | write:record (+ write:payroll for payroll-*) | `{cells[], status}` | 201 |
| POST | /records/{screen}/bulk | write:record | `{items[{cells, status}]}` | `{created}` |
| PUT | /records/{screen}/{id} | write:record | `{cells, status}` | RecordOut |
| DELETE | /records/{screen}/{id} | delete:record | | 204 soft delete |
| GET / PUT | /settings/{screen} | read / write:setting | `{values{field: value}}` | `{field: value}` |
| GET | /audit-logs | read:audit | `resource, page, size` | Page[AuditOut] |
| GET / POST | /attendance-requests | read / write:attendance | AttendanceRequestIn | typed legacy table |
| PATCH | /attendance-requests/{id}/decision | approve:attendance | `{status}` | |
| GET / POST | /leave-requests | read / write:leave | LeaveRequestIn | typed legacy table |
| PATCH | /leave-requests/{id}/decision | approve:leave | `{status}` | |
Screens starting with `req:` or longer than 80 characters return 404 here.

## Requests (`endpoints/requests.py`, prefix /requests)
| Method | Path | Auth | Body / query | Returns |
| --- | --- | --- | --- | --- |
| GET | /requests/{screen} | read:request | `page, size<=200, state` | Page[RequestOut `{id, screen, data, status, created_by, created_at, mine, can_decide, final_on_approve, awaiting_me, can_delete}`]; requesters see own, approvers see routed, HR sees all |
| POST | /requests/{screen} | write:request | `{data{...}, uploaded?}` up to 200 KB (`uploaded: true` = a row of an Upload Excel sheet, approved at once when the login holds `approve:request`); reserved keys `route, level, approvals, status, requesterId, addedBy, addedOn, flag` are stripped | 201; duplicates refused per `DUPLICATE_KEYS`; a second `employee-exit` for an employee whose exit is still open is refused (422) |
| PATCH | /requests/{screen}/{id}/decision | read:request + approver logic | `{decision: Approved/Rejected/Cancelled, remark}`; Cancelled: the requester while it waits, or `delete:request` on a payroll list (also after approval while that month's payroll is not saved, else 409) | RequestOut (`can_cancel`); HR out of turn = Forcefully Approved |
| DELETE | /requests/{screen}/{id} | delete:request | - | 204; only a request that has not taken effect (see requests-approvals rule 12); 409 otherwise; an exit takes its clearance and interview rows with it |
| PATCH | /requests/{screen}/{id}/flag | read:request | `{flag}` | RequestOut |
Screen name pattern `^[a-z][a-z0-9-]{1,50}$`. Default chain: Employee Reporting Line Manager; `leave-request`: Line Manager then HR; `letter-request`, `employee-change`: HR.

## Attendance (`endpoints/attendance.py`; HR = approve:attendance)
| Method | Path | Auth | Body / query | Returns |
| --- | --- | --- | --- | --- |
| GET | /attendance/days | HR | `from_date, to_date, type, page, size=30` + OrgFilter | Page[DayRow `{employee_id, code, name, details, day, shift, schedule_in, schedule_out, date_in, time_in, date_out, time_out, status, flags}`] |
| PUT | /attendance/days | HR | `{rows[{employee_id, day, date_in, time_in, date_out, time_out}]}` <=2000 | `{saved}`; 422 out before in, future day |
| POST | /attendance/register | HR | `{from_date, to_date, rows[]}` marks P, P(L), A, H | `{saved, skipped}` |
| POST | /attendance/repost | HR | `{from_date, to_date}` + OrgFilter | RepostOut |
| GET | /attendance/reposts | HR | | last 200 |
| GET / PUT | /attendance/shifts | HR | ShiftEdits `{rows[{employee_id, day, shift}]}` | Page[ShiftRow] / `{saved}` |
| POST | /attendance/shift-upload | HR | `{from_date, to_date, rows[]}` | `{saved, skipped}` |
| GET | /attendance/close | HR | `year, month, page, size=10` + OrgFilter | Page[CloseRow: total_days, scheduled_days, paid_days, present, absent, missing, lwp, lwop, sandwich, club, penalties, total_deduction, ot_*] |
| GET | /schedules | HR | `year, month, name` + org filters | ScheduleOut[] `{id, name, year, month, days, employees, ...}` |
| POST / PUT / DELETE | /schedules[/{id}] | HR | `{name, year, month, days{}}` | |
| GET / PUT | /schedules/{id}/employees | HR | `{employee_ids}` | int[] |
| POST | /schedules/copy | HR | `{from_year, from_month, to_year, to_month}` | `{schedules, employees}` |
| GET | /schedules/unscheduled[/file] | HR | `year, month` | list / xlsx |
| GET | /schedules/roster | HR | `year, month, name` | `{members[], unscheduled[]}` (each `{id, code, name, designation, department}`; the popup under a schedule's Employees count) |
| POST | /schedules/roster | HR | `{year, month, name, employee_ids[]}` | `{saved}` (Set Shift: puts active employees with no schedule that month on the named schedule; people already scheduled are skipped; 404 unknown schedule) |
| POST | /schedules/roster/unschedule | HR | `{year, month, name, employee_ids[]}` | `{removed}` (Unschedule: takes the chosen employees off the named schedule for the month; they become unscheduled) |
| POST | /schedules/upload | HR | `{year, month, rows[{EmployeeCode, ScheduleName}]}` | `{saved, skipped}` |
| POST | /attendance/device-punches | header `X-Device-Key` | `{punches[{punch_code, timestamp}]}` <=5000 | ingest result `{days_saved, kept_manual_days, unknown_codes, employees, from, to, punches_read?, ignored}` |
| POST | /attendance/device-punches/upload | HR | file .txt/.dat/.csv/.xlsx | ingest result |
| POST | /attendance/devices/sync | HR | `{record_id}` of an `org-biometric-device` row | sync result |
| POST | /attendance/devices/status | HR | `{record_ids}` (empty = all devices) | `{items: {<id>: {connected, message, via, serial, device_time, users, records, checked_at}}}` |
| POST | /attendance/devices/set-time | HR | `{record_id}` | `{time}` |
| GET | /attendance/device-key | write:setting | - | `{exists, hint, path}`; never the key (only its SHA-256 is stored; `hint` is its last four characters) |
| POST | /attendance/device-key/rotate | write:setting | - | `{key, hint, path}`; creates or replaces the device key and shows it this once (audited) |
| GET | /attendance/shift-of | own or approve:request | `employee_id, day` | `{shift}` |

## Leave (`endpoints/leave.py`, prefix /leave) and staffing (`endpoints/staffing.py`)
| Method | Path | Auth | Query | Returns |
| --- | --- | --- | --- | --- |
| GET | /leave/days | read:leave | `from_date, to_date, duration` | `{days}` working days minus holidays |
| GET | /leave/summary | read:leave; own or approve:leave/approve:request | `employee_id, on` | SummaryLine[] `{leave_type, entitled, taken, pending, club_sandwich, carried_over, compensatory, balance, available, quota_start, quota_end}` |
| GET | /leave-quotas, /leave-balances, /work-schedules (+ /options) | read:staffing | `q, department, station, leave_type/period/schedule_name, page, size` | Page of imported rows |

## Payroll (`endpoints/payroll.py`, prefix /payroll)
| Method | Path | Auth | Body / query | Returns |
| --- | --- | --- | --- | --- |
| GET | /payroll/upload/template | write:payroll | | PayrollUploadTemplate.xlsx |
| POST | /payroll/upload | write:payroll | file, `pending` | `{kind, summary}`; kinds payroll-summary, payroll-disbursement, salary-sheet, salary-change |
| GET / PUT | /payroll/salaries/{employee_id} | read / write:payroll | `{payroll_setup, salary_type, monthly_gross, details}` | SalaryOut |
| POST | /payroll/run | write:payroll | `{year, month, payroll_setup}` + OrgFilter | `{payslips, skipped, skipped_total}` |
| POST | /payroll/preview | write:payroll | `{year, month, payroll_setup, employee_ids[]?}` + OrgFilter | `{payslips[{employee_id, code, name, details, payroll_setup, payslip_period, annual_salary, earnings[], others[], deductions[] (income tax last), earnings_total, others_total, deductions_total, net, held, existing_status, remarks[]}], notes[], notes_total}`; saves nothing (Process Payroll > Preview) |
| POST | /payroll/save | write:payroll (+ approve:payroll when `disburse`) | `{year, month, payroll_setup, employee_ids[], hold_ids[], disburse}` + OrgFilter | `{saved, disbursed, waiting, held, skipped[], skipped_total}`; makes the payslips of the chosen employees like Run Payroll, saves `hold_ids` on hold, with `disburse` pays those that are Approved (auto approval chain) and not held |
| GET | /payroll/payslips | read:payroll | `year, month, payslip_status, disburse, payroll_setup, payslip_type, search (name or code), page, size` + OrgFilter | Page[PayslipOut] |
| GET | /payroll/payslips/{id} | own approved slip (with `X-Payslip-Token`) or read:payroll | | PayslipOut |
| POST | /payroll/payslips/{id}/unlock | own approved slip | `{password}` | `{token}` (10 min, that payslip only); 400 wrong password, 429 after 5 wrong in 10 min |
| POST | /payroll/payslips/decision | approve:payroll | `{ids, decision (Approved, Rejected or Reversed), remark}` | `{changed}`; Reversed (reason required) puts an Approved or Rejected, not disbursed, Salary payslip back to Pending |
| POST | /payroll/payslips/disburse | approve:payroll | `{ids}` | `{changed}` |
| GET | /payroll/payslips/{payslip_id}/document | own approved payslip (with `X-Payslip-Token`) or read:payroll | The payslip as a page (same as the Payslips report page): title, period, employee box, Earning / Deduction / Total Years To Date, net payment in words. |
| POST | /payroll/unsave | delete:payroll | `{year, month, payroll_setup, employee_ids[]}` + OrgFilter (no `employee_ids` = the whole payroll the filters reach) | `{unsaved, kept[], kept_total}`; disbursed payslips are kept; 404 nothing saved; 403 once the payroll is closed (after the lock day) unless the login has `approve:payrollunlock` |
| DELETE | /payroll/payslips/{id} | write:payroll | | 204 |
| GET | /payroll/my-payslips | current_user | | PayslipOut[] |
| GET | /payroll/balances/{employee_id} | read:payroll | | `{pf_balance, gratuity_balance, monthly_gross, loans}` |
| POST | /payroll/distribution/preview | read:payroll | `{year, month}` + OrgFilter | split by station percentages |
| GET | /payroll/bank-advice | read:payroll | `year, month, employee_group, label, entity` + OrgFilter | `{rows, skipped, total, label}` |
| POST | /payroll/preview/sheet | write:payroll | same body as /payroll/preview + OrgFilter | xlsx of the unsaved run (rolled back, nothing stored); 404 when nothing would be made |
| POST | /payroll/payslips/reverse-disbursement | approve:payroll | `{ids[], remark?}` | `{changed, kept}`; disbursed Salary payslips are removed (employee back on Run Payroll), ledger rows kept |
| GET | /payroll/disbursements | read:payroll | `employee_id?, year?, month?` | ledger rows (same shape plus `payslip_id, employee_id, year, month`) |
| GET | /payroll/payslips/{id}/disbursements | read:payroll | - | `[{id, action (Disbursed/Reversed), amount, by, remark, at}]` oldest first |
| GET | /payroll/payslips/sheet | read:payroll | `year, month, payroll_setup` + OrgFilter | xlsx `PayrollFTMO<Mon><YY>-<Company>.xlsx` (Employee Payslip Detail; all Car Allowance lines in one `CarAllowance` column); 404 when the month has no payslips |
| GET | /payroll/bank-advice/file | read:payroll | same | CSV `IBFT-Payroll<Month>-<yy>-<yyyymmdd>.csv` |
| GET | /payroll/allowance-change-export | read:payroll | | AllowanceChange.csv |

## Separation (`endpoints/separation.py`, prefix /separation; HR = write:payroll)
`GET /separation/policy` (read:request; `exit_type, reason, notice_status, leaving_date, resignation_date`) → rehire eligibility, cooling off, notice deduction. `POST /separation/final-settlement/preview` (HR + OrgFilter) → FnfRow[]; `POST /separation/final-settlement/save` `{exit_ids}`; `PUT /separation/interviews/{id}` (approve:request) `{template, answers[], evaluation, remarks, interview_date}`; `GET /separation/ready-count`.

## Letters (`endpoints/letters.py`, prefix /letters; WRITE = write:letter)
`GET /letters/kinds` (current_user) → kinds and extra fields; `POST /letters/preview` and `POST /letters` (WRITE) `{employee_id, kind, fields{}, issue, note}`; `GET /letters` (HR sees all, others their own; `code, name, kind, state, from_date, to_date, page, size`); `GET /letters/{id}`; `PUT /letters/{id}` `{subject, body}`; `POST /letters/{id}/issue`; `POST /letters/{id}/cancel`.

## Help Desk (`endpoints/helpdesk.py`, prefix /helpdesk)
`GET /helpdesk/options` → categories, priorities, states. `POST /helpdesk/tickets` (write:ticket) `{category, subject, description, priority, confidential}`; `GET /helpdesk/tickets` (`state, category, priority, search, mine, overdue, page, size`; non-HR see their own); `GET /helpdesk/summary` (approve:ticket); `GET /helpdesk/tickets/{id}`; `POST .../comments` `{body, internal}`; `PATCH /helpdesk/tickets/{id}` `{status, priority, assigned_to_id, resolution}`. Overdue after 5 days. Grievances are always confidential.

## Notifications, uploads, data quality
- `GET /notifications?limit=30` → `{items[], unread}`; `POST /notifications/read-all`; `POST /notifications/{id}/read`; `DELETE /notifications/{id}` (all current_user).
- `GET /uploads/templates` → 30 templates; `GET /uploads/templates/{key}?from_date&to_date&fields` → xlsx (`fields`: comma separated columns an Employee Specific sample keeps); `POST /uploads/parse` (file) → `{rows, count}` (nothing stored).
- `GET /data-quality/summary`, `GET /data-quality/issues?rule=&page&size` (approve:employee).

## Reports and dashboards
- `GET /reports/{report_id}` (payroll ids need read:payroll, others approve:attendance) with OrgFilter + the report's own query params (`t_*` toggles = "ON", `extras` pipe separated). Returns `{id, title, subtitle, columns, rows, supported, note, headers, printed_by, printed_on, employees}`. Providers in `services/reports.py` (`@report(...)`), ids match `src/data/reportDefs.json`.
- `GET /reports/{report_id}/csv` (same permissions and query as the report): the upload file of a report that is a bank sheet (`Result.csv`; Salary Advice with Format IBFT / FT Sheet Format): the columns and lines exactly as the bank reads them; 404 for any other report. The report response carries `csv`.
- `GET /reports/{report_id}/xlsx` (same permissions and query as the report): the Excel workbook of a report that has its own layout (`Result.export`; today the Loan Balance Report, `loanreport`): company and title on top, the column row at row 6 with a filter, the lines with numbers as numbers, a blank line and a Grand Total; a report without its own layout downloads its table as a workbook with every cell text (`report_xlsx.plain`: account numbers, codes and CNICs stay as typed); 404 when the report has no rows (report pages, such as payslips, still download as CSV from the browser). The report response carries `excel` (true when the download exists) and `company`.
- `GET /dashboard/options` (read:employee); `GET /dashboard/attendance` and `/dashboard/attendance/entries` (approve:attendance); `GET /dashboard/payroll/{card}?year&month` (read:payroll); `GET /dashboard/matrix` (approve:attendance); `GET /dashboard/organogram?parent` (read:employee); `GET /dashboard/ess?month=YYYY-MM&employee_id`; `PUT /dashboard/ess/photo` `{image}`; `POST /dashboard/ess/mark` (write:attendance). `GET /dashboard/system` (full access `*` or the hidden developer; 404 otherwise): live CPU, memory, disks, database ping and website speed. Nothing is stored.

Closed payroll (30 Oct 2026): `POST /payroll/run`, `/payroll/save`, `/payroll/unsave`, `DELETE /payroll/payslips/{id}` and filing, approving or deleting a Tax Adjustment answer 403 "The payroll of <month> <year> is closed ..." for a month past its lock day (the 8th of the following month, Payroll Setup > Payroll Option > Payroll Lock Day) unless the login has `approve:payrollunlock` (the system administrator; only somebody who holds it can give it).

Total: 192 routes (the complete generated list with permissions is in [17-routes.md](17-routes.md)). Routers are registered in `backend/app/api/v1/api.py` in this order: staffing, auth, access, org, workflow, requests, notifications, uploads, letters, helpdesk, dataquality, leave, attendance, payroll, separation, reports, dashboard, chat, system_logs.
- `GET /mail/settings` (read:setting) → the mail server in use without its password (`password_set`, `source` app / env / none); `PUT /mail/settings` (write:setting) saves it (`password` null keeps, empty clears); `POST /mail/test` (write:setting) sends one test email with the form values and returns `{ok, message}`; `GET /mail/status` (any login) → `{enabled, source}`. `/settings/secret:*` is refused by the generic settings endpoints.

## HR Assistant (`endpoints/chat.py`, prefix /chat; any signed-in login, each tool checks its own permission)
- `GET /chat/session` → `{messages[], welcome, quick_actions[], ai{mode,note}, retention_hours}`; `DELETE /chat/session` (New Chat) → the same, empty.
- `POST /chat/messages` `{text, client_id}` → `{message, ai}`; `client_id` makes a retried send return the first answer. 429 after 30 messages in 5 minutes.
- `POST /chat/confirm` `{action_id, digest}` and `POST /chat/cancel` `{action_id}` → `{message, ai}`. The ids and digest come from the summary the server sent; nothing else is accepted (no employee, role, tool or `confirmed` flag). A repeated confirm returns the first result and files nothing more.
- Blocks in `message.blocks[]`: `navigation`, `quick_replies`, `date_picker`, `details`, `table`, `summary`, `result`, `notice` (schemas in `backend/app/schemas/chat.py`). Rules and tools: [06-logics/chat-assistant.md](06-logics/chat-assistant.md).

## Encrypted gateway (`endpoints/gateway.py`)
- `GET /g/key` → `{key}`: the server's public ECDH key. `POST /g` `{k, n, d}` (the page's public key, iv, AES-256-GCM ciphertext of `{m, p, h, b, f}`) → `{n, d}` with `{s, h, b}` inside: the call is run inside the application with the person's own token and its status, content headers and body come back sealed. Key agreement: ECDH P-256 then HKDF-SHA256 (info `inoviohcm-gateway`, empty salt); the server key comes from `JWT_SECRET`, so nothing is stored. With `GATEWAY_ONLY=true` every other /api/v1 route refuses a direct call unless it carries the developer's token (device pushes excepted).

## Database (`endpoints/developer.py`; the hidden developer login only, everybody else gets 404)
- `GET /developer/openapi` → the OpenAPI description of every route (production serves no `/docs` or `/openapi.json`; the developer reads it here).
- `GET /developer/tables` → `[{name, columns, rows, keyed}]`: every table of the models with its row count.
- `GET /developer/tables/{name}?page=&size=&q=` → `{columns[], rows[], total}`: a page, newest key first; `q` searches text and number columns; password columns are masked.
- `POST /developer/tables/{name}/rows` `{values}`, `PUT /developer/tables/{name}/rows` `{key, values}`, `POST /developer/tables/{name}/rows/delete` `{key}`: add, change, delete one row. Values are text, converted to the column type; password columns cannot be written; each write is audited (`db_insert`, `db_update`, `db_delete`, resource `database`, the column names and key only).
- Table and column names come from the models, never from the request. The developer login (`role = system_developer`) has `*`; it is created with `backend/scripts/create_developer.py` or by another developer on `POST /users`, and is hidden from `GET /users`, `/audit-logs` and the system logs of everybody else.

## System Logs (`endpoints/system_logs.py`, `services/system_log.py`; `read:datalog` for /data, `read:lastlogin` for /last-logins, either for /options)
- `GET /system-logs/data` → `{rows[], total}`: the Data Logs lines, newest first, at most 5000 (`total` says how many matched). Query: `from`, `to` (yyyy-mm-dd), `module`, `logType`, `userName` (repeat for several), `employeeName`, `code`, `iPAddress`, `screenResolution`, and the organisation filters `countryName`, `provinceName`, `cityName`, `areaName`, `vendorName`, `stationName`, `departmentName`, `subDeptName`, `employeeGroup` (repeat for several). Unknown names are ignored; a date that is not yyyy-mm-dd is 422.
- `GET /system-logs/last-logins` → `{rows[], total}`: each login's latest successful sign-in (same filters except the dates, module and log type).
- `GET /system-logs/options` → `{people[], lookups{}}`: the logins and the organisation values the filters offer.
- `POST /auth/logout` (any login) ends the login's sessions (adds one to `users.token_version`, so every token issued before is refused), clears the session cookie and writes the Logout line.
- Sign-in (`/auth/login`, `/auth/2fa/verify`, `/auth/2fa/enable`, `/auth/refresh`) also sets the cookie `inoviohcm_session` (`HttpOnly`, `SameSite=Strict`, path `/api`, `Secure` in production and over https). The web app signs its calls with that cookie plus the header `X-Requested-With: InovioHCM`; without the header, or with a foreign `Origin`, the cookie is ignored. Any other client sends `Authorization: Bearer <access_token>` as before.
- `POST /attendance/device-punches` answers 429 after 10 wrong device keys from one address in 15 minutes.
- `POST /requests/employee-exit` needs `write:employee`. `POST /requests/employee-profile-request` and `/employee-info-request` clean their `payload` (`services/request_payload.py`) and cannot be edited with `PUT`. A payroll request amount above 100,000,000 is refused (422).
- Lines are written by `POST /auth/login` (Login, Login Failed) and by a middleware in `main.py` that logs every successful change and every opened record, report or dashboard. The web app sends its screen size in the `X-Screen-Resolution` header.

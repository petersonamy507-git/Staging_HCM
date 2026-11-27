# 14. Roadmap and scaling plan

Read this when: you plan the next sprint or a scaling change.
Skip it when: you are fixing today's bug.

Effort: S = under a day, M = 1 to 3 days, L = a week or more. All estimates are [ASSUMED].

## Infrastructure
| Item | Why | Effort | Depends on |
| --- | --- | --- | --- |
| Production hosting (RDS MySQL 8, uvicorn behind gunicorn, nginx/CloudFront for `dist/`, TLS) | Nothing is deployed | L | hosting decision [UNKNOWN] |
| Secrets in a vault, separate staging/production `.env` | `JWT_SECRET`, DB password | S | hosting |
| Automated MySQL backups and a tested restore | Payroll data | S | hosting |
| CI: pytest + `tsc --noEmit` + `alembic check` on every push | No CI today | S | GitHub repo exists |
| Process manager for the device sync thread (or move it to a scheduled job) | A thread inside the API process dies with it | M | hosting |

## Performance
| Item | Why | Effort | Depends on |
| --- | --- | --- | --- |
| Server-side paging for the employee list in `AppProvider` | Every employee is loaded at sign-in | M | none |
| Indexes on `users.employee_id`, `tickets.assigned_to_id`, `ticket_comments.user_id` | Missing FK indexes | S | migration |
| Cache `attendance.shifts` and schedule templates per request | Reports and dashboards query them repeatedly | S | none |
| Attendance Summary beyond 400 days / 62-day day-level limits | HR asked for yearly summaries | M | none |

## Features
| Item | Why | Effort | Depends on |
| --- | --- | --- | --- |
| Payroll cycle 26th to 25th (Month Start Day) in `payroll.calculate` and Attendance Close | Company rule not applied | M | tests |
| Payslip approval levels HR → Finance → CEO | Questionnaire rule | S | Finance and CEO logins |
| Processing Entity for the 622 blank employees (upload or bulk edit) | Sheet and bank file completeness | S | HR data |
| "Processed on" status column in the Payroll Summary sheet | Match the disbursement workbook | S | none |
| Hold Salary report | View Report points to payroll summary | S | report provider |
| Night Shift hours, weekend rows in hand-made schedules | 8 employees unplanned | S | HR answer |
| Geo-Location enforcement at sign-in and web attendance | Settings stored only | M | none |
| System Configuration switches wired to behaviour | Stored only | M | per switch |
| Employee Matrix world map | QA item | S | none |
| Recruitment, Performance, Training | Phase 2 | L each | HR requirements |
| Single sign-on with company email | Questionnaire wish | M | identity provider [UNKNOWN] |
| Attachment storage (S3 or disk) | Only names kept | M | hosting |

## Quality and refactors
| Item | Why | Effort | Depends on |
| --- | --- | --- | --- |
| Playwright flows (sign-in, Amend Attendance, Employee Role, Process Payroll, Bank Advice) | No frontend tests | M | none |
| Apply request effects on the server (`EFFECTS` of `src/lib/requests.ts` into `decide_request`: transfer, resignation, profile, info) | The approver's browser still makes the employee API call (decision 97); the HR Assistant's approvals skip it | M | none |
| One device key per device, limited to its station's punch codes | A shared key signs every device (security review A7) | M | none |
| Sign-in counters in a shared store; requester and approver columns on `list_records` | Several workers count separately; request lists still filter JSON as text for non-HR logins (security review A6, A13) | M | Redis or a migration |
| Split `RequestPage.tsx`, `CatalogPage.tsx` dispatcher, `style.css` into per-area files | Readability | M | none |
| Retire the typed `attendance_requests` / `leave_requests` tables in favour of `req:*` | Two mechanisms | M | data check |
| Convert string dates on `employees`, `announcements`, `polls` to `Date` | Sorting and range queries | M | migration + import changes |
| Remove `scripts/` screenshot tooling from the product repo | Noise | S | none |

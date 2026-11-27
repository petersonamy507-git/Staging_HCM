# 02. Strategy and plan

Read this when: you decide what to build next or how to order work.
Skip it when: you have a specific task already (go to the module's file in [06-logics/](06-logics/README.md)).

## How the project was built

1. Transcribe the FlowHCM screens (screenshots, manuals, QA lists from the HR team) into declarative definitions (`src/data/*`), then back each screen with a typed FastAPI endpoint and MySQL.
2. Load the company's history from FlowHCM's Excel exports so figures match the old system before go-live.
3. Fix what the HR team flags in QA rounds (image batches), screen by screen, verifying each fix in the browser.
4. Keep the rules written down (`docs/PROJECT_FLOW.md`, module docstrings, this pack) as they are settled.

## Phases

| Phase | Scope | State (2026-10-24) |
| --- | --- | --- |
| 1 must-have | Employee data, Attendance, Leave, Payroll, ESS | Built; QA rounds continue |
| 1 top problems | Letters, Help Desk, Data Quality | Built |
| 1 data | Import of employees, quotas, balances, schedules, payslips, attendance detail, disbursements, shift lists | Done for Sept to Oct 2026 history |
| 1 access | Role templates with editable permissions | Built 2026-10-24 |
| Go-live | Hosting, SMTP, real passwords, payslip approval levels, backups | Not started |
| 2 | Recruitment, performance, training, SSO, accounting posting, mobile | Not started |

## Priorities for the next steps, in order

1. **Go-live readiness** (blocks everything else being useful): choose hosting (README AWS checklist), set `JWT_SECRET`, `SMTP_*`, `CORS_ORIGINS`, real employee passwords instead of `123`, backups. Why first: the data is already loaded and the HR team is testing on screens.
2. **Data gaps that distort reports**: set the Processing Entity for the 622 employees without one; give the 8 "Night Shift" employees a real shift; decide whether to load attendance before September 2026 so the Attendance Summary stops showing early days as absent.
3. **Payroll cycle**: make the engine honour Month Start Day 26 (the company pays 26th to 25th) and configure the HR, Finance, CEO payslip approval levels. Why: payroll is the highest-risk output.
4. **Frontend tests**: Playwright flows for sign-in, Amend Attendance, Employee Role permissions, Process Payroll, Bank Advice. Why: every QA round so far was verified by hand.
5. **Remaining QA items**: Employee Matrix world map, System Configuration switches that do nothing yet, Hold Salary report, "Processed on" column in the Payroll Summary sheet, Geo-Location enforcement.
6. **Phase 2 modules** only after the above.

## Step order for any new screen

Definition (`src/data`) → endpoint and service → migration if needed → tests → browser check → `docs/PROJECT_FLOW.md` and the module file in `06-logics/` → [12-status.md](12-status.md) and [11-history.md](11-history.md). The reusable prompt is in `.claude/commands/new-feature.md`.

# InovioHCM

In-house HR system for the Inoviotech group that replaces FlowHCM screen for screen: employees, attendance (ZKTeco devices), leave, payroll (payslips, UBL IBFT bank file), separation, letters, help desk, reports, dashboards.

## Stack
- Frontend: React 19 + TypeScript + Vite in `src/` (one stylesheet `src/style.css`, declarative screens in `src/data/`).
- Backend: FastAPI + SQLAlchemy 2 + Alembic in `backend/app/`, MySQL 8 (`inoviohcm`), Python venv `backend/.venv`.
- Imports of FlowHCM Excel exports: `backend/scripts/import_xlsx.py`.

## Run and test (PowerShell, from `D:\flowhcm`)
```powershell
cd backend; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000   # API, docs at /docs
npm run dev                                                                                      # frontend on 5173
.\backend\.venv\Scripts\python.exe -m pytest backend -q                                          # 458 tests, ~11 min, SQLite
npx tsc --noEmit                                                                                 # type check
cd backend; .\.venv\Scripts\python.exe -m alembic upgrade head                                   # migrations
```
Config lives in `backend/.env` (never commit). Restart uvicorn after Python edits.

## The 10 rules
1. Match the FlowHCM screens: every change comes from a screenshot, QA list or workbook; verify in the browser before you finish.
2. Permissions are `verb:resource` data. Use `require("...")` or `access.allows(user, ...)`; never decide from `users.role` or a template name; never set `users.role` by hand (`access.sync_login_role`).
3. Services hold the rules (`backend/app/services/*.py`, docstring first); endpoints validate, check permission, call the service, `audit.record`, commit.
4. Lists and requests are `list_records` rows (`constant-*`, `catalog-*`, `org-*`, `payroll-*`, `req:<screen>`); define screens in `src/data/*.ts`, not as new pages.
5. Imports are idempotent and never touch `amend`/`request`/`upload` attendance days or payroll-run payslips; replace only your own `source`.
6. Migrations are additive, reviewed, never run at startup; never drop the database.
7. Night shifts: `date_out` is the next day; punches belong to the shift whose window they fall in (4 h before start to 5 h after end).
8. Dates: `src/lib/dates.ts` (`isoDate`, `addDays`, `endDateOf`, `clock12`); never `toISOString().slice(0, 10)`. Native `type="date"`/`type="time"` inputs only.
9. Money is `Decimal`; whole rupees only in the bank file. Audit every write; never log passwords.
10. After any change update `docs/12-status.md`, `docs/11-history.md`, `docs/07-decisions.md` when a choice was made, the module file in `docs/06-logics/`, and `docs/PROJECT_FLOW.md` when a business rule changed.

## Docs map (`docs/`)
| File | Read it when |
| --- | --- |
| [00-onboarding-prompt.md](docs/00-onboarding-prompt.md) | You open this project in Claude Code for the first time |
| [01-info.md](docs/01-info.md) | You need the product, customer, users and success criteria |
| [02-strategy.md](docs/02-strategy.md) | You decide what to build next |
| [03-architecture.md](docs/03-architecture.md) | You need folders, request flow, storage patterns |
| [04-data-model.md](docs/04-data-model.md) | You touch a table, a JSON column or a migration |
| [05-api.md](docs/05-api.md) | You call or change an endpoint (192 routes, permissions) |
| [18-security-review.md](docs/18-security-review.md) | You need the penetration test findings, fixes and remaining risks |
| [19-stress-testing.md](docs/19-stress-testing.md) | You size the server, chase a slow screen or a hang, or run the stress test (`backend/scripts/stress`) |
| [17-routes.md](docs/17-routes.md) | You need every page address and every API route at once (generated from the code) |
| [06-logics/README.md](docs/06-logics/README.md) | You change a module's rules (one file per module) |
| [07-decisions.md](docs/07-decisions.md) | You wonder why something is built this way |
| [08-conventions.md](docs/08-conventions.md) | You write or review code |
| [09-setup.md](docs/09-setup.md) | You set up a machine, env vars, DB, imports, deploy |
| [10-testing.md](docs/10-testing.md) | You run or add tests; what must never break |
| [11-history.md](docs/11-history.md) | You need the build order and what changed |
| [12-status.md](docs/12-status.md) | You start a session: done, in progress, broken |
| [13-known-issues.md](docs/13-known-issues.md) | Something looks wrong, or before go-live |
| [14-roadmap.md](docs/14-roadmap.md) | You plan scaling or the next features |
| [15-integrations.md](docs/15-integrations.md) | Devices, bank file, SMTP, Excel, JWT |
| [16-glossary.md](docs/16-glossary.md) | A term is unclear |
| [PROJECT_FLOW.md](docs/PROJECT_FLOW.md) | Business rules and lifecycle in prose (keep in step with 06-logics) |

Reusable prompts: `.claude/commands/new-feature.md`, `review.md`, `update-docs.md`. Reference material: `docs/FlowHCM-Manual/`, `docs/screen-specs/`, `src/data/workScreens.json`, `src/data/reportDefs.json`.

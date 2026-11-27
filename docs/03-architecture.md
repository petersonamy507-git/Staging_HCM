# 03. Architecture

Read this when: you need to know where code lives, how a request flows, and which patterns to follow before adding anything.
Skip it when: you only need an endpoint or a field (see [05-api.md](05-api.md) and [04-data-model.md](04-data-model.md)).

## Stack

| Layer | Technology | Where |
| --- | --- | --- |
| Frontend | React 19, TypeScript 7, Vite 6, react-router-dom 7. No UI library, no chart library (hand-written SVG), one global stylesheet | `src/` |
| Backend | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, PyJWT, bcrypt, openpyxl, pyzk | `backend/app/` |
| Database | MySQL 8 (utf8mb4). Tests use in-memory SQLite | `backend/alembic/` |
| Dev tooling | `npm run dev`, uvicorn, pytest, `.claude/launch.json` preview servers | root, `backend/` |

## Folder structure

```
D:\flowhcm
  CLAUDE.md                 entry point for Claude Code
  docs/                     this pack + PROJECT_FLOW.md (business rules) + FlowHCM-Manual/ (reference .docx) + screen-specs/
  .claude/launch.json       preview servers: backend 8000, frontend 5173, sandbox-api 8001 (SQLite), sandbox-web 5174
  .claude/commands/         reusable prompts (new-feature, review, update-docs)
  index.html                title, favicon, Poppins font link
  vite.config.ts            dev/preview proxy of /api and /health to VITE_BACKEND_URL
  src/
    main.tsx, App.tsx       mount, BrowserRouter, routes, sign-in gate
    style.css               the only stylesheet (CSS variables, theme v2 navy/teal, per-screen sections)
    types.ts                shared domain types
    state/AppProvider.tsx   global context: account, employees, lists, settings, notifications, dialogs
    lib/                    api.ts (fetch wrapper), access.ts (menu gating), requests.ts (request API), attendance.ts, dates.ts, chains.ts, options.ts, uploads.ts, notifications.ts
    data/                   declarative definitions: screens.ts (menu table), catalog.ts (nav, seed), constants.ts (46+ "Manage" catalogs), catalogs.ts, orgCatalogs.ts, payrollCatalogs.ts, requests.ts (request Specs), reports.ts + reportDefs.json, uploads.ts, workScreens.json, tenant.json
    components/
      layout/               AppShell (top bar), ModuleFrame + SideNav (left menu), Logo
      pages/                route-level screens: CatalogPage (dispatcher), RequestPage (generic request engine), EmployeeForm, EmployeeRolePage + PermissionMatrix, ReportsPage, DashboardPage, Organization pages, ...
      lists/                CatalogTable (generic CRUD table), MasterList, SettingsForm, RecordMenu, ApprovalChainEditor
      attendance/           AmendAttendance, AmendEmployeeShift, AttendanceClose, SchedulePage, MultipleShift, Shared (OrgFilters, Pager, GridUpload)
      payroll/              PayrollSetupPage, SalarySetupPage, PayrollRuns (ProcessPayroll, PayslipApprovals, ProcessSalaryDistribution + BankAdvicePanel), PayslipSheet, MultipleOvertime, UploadPayrollPage
      dashboard/            Ess/Attendance/Payroll/Matrix/Organogram dashboards, Charts, Common
      separation/, letters/, helpdesk/, modals/, ui/
  backend/
    app/main.py             create_app(): CORS, validation and DB error handlers, /health, /api/v1 router, device sync thread
    app/core/config.py      Settings (env), permissions.py (roles, RESOURCES, VERBS, GROUPS, ALL_PERMISSIONS), security.py (JWT, bcrypt)
    app/api/deps.py         current_user (attaches user.effective permissions), require(permission)
    app/api/v1/api.py       router registration order
    app/api/v1/endpoints/   17 routers (see 05-api.md)
    app/models/             SQLAlchemy models: identity, workflow, attendance, payroll, staffing, access
    app/schemas/            Pydantic: auth.py, common.py (Page, Message), hr.py
    app/services/           business logic, one module per concern (see 06-logics/)
    app/data/upload_templates.json   30 Excel upload templates
    alembic/versions/       11 migrations, additive only
    scripts/                init_db.py, seed.py, import_xlsx.py
    seed/                   fictional sample data JSON
    tests/                  pytest suite (374 tests)
  scripts/                  Playwright screenshot tools for the reference app (not part of the build)
```

## Request flow

```mermaid
sequenceDiagram
  participant B as Browser (React)
  participant V as Vite proxy /api
  participant F as FastAPI router
  participant D as deps.current_user / require()
  participant S as services/*
  participant M as MySQL
  B->>V: fetch /api/v1/... with Bearer token (lib/api.ts)
  V->>F: forwarded request
  F->>D: decode JWT, load User, compute user.effective = access.permissions_of(db, user)
  D-->>F: 401 / 403 or the User
  F->>S: validated Pydantic body + Session
  S->>M: SQLAlchemy queries
  S->>S: audit.record(...) on writes, notifications, mailer queue
  F-->>B: JSON (Page{items,total,...}) or 422 {detail, errors[]}
```

- Sign-in: `POST /auth/login` returns a JWT (60 min, or 30 days with Remember me). `lib/api.ts` stores it under `inoviohcm.token` in sessionStorage or localStorage. A 401 clears it and fires the `inoviohcm:unauthorized` event; `AppProvider` resets the session.
- After sign-in `AppProvider` loads `/auth/me` (role and `permissions`) and every employee (`/employees?size=200`, paged) into memory. Most screens filter that list client-side; attendance, payroll and reports page on the server.
- Permission checks happen once per request in `current_user`; `require("verb:resource")` and `access.allows(user, permission)` read the cached set. See [06-logics/access-roles.md](06-logics/access-roles.md).

## Data flow for the three storage patterns

```mermaid
flowchart LR
  subgraph Typed tables
    E[employees] --- U[users]
    E --- AD[attendance_days]
    E --- PS[payslips]
    E --- ES[employee_salaries]
    E --- WS[work_schedules] --- ST[schedule_templates]
    E --- SO[shift_overrides]
  end
  subgraph Generic rows
    LR["list_records(screen, cells JSON)"]
    SV["setting_values(screen, field, value)"]
  end
  LR -->|"constant-*, catalog-*, org-*, payroll-*"| Lists[Manage lists, Shift Plan, devices, funds]
  LR -->|"req:<screen>, cells[0] = request dict"| Requests[All self-service requests]
  SV -->|"payroll-setup:<name>, attendance-general, approval-chains, biometric"| Settings
```

1. **Typed tables** for data the engines compute on (employees, attendance, payroll, schedules, letters, tickets, notifications, access).
2. **`list_records`** for every "Manage ..." list and every request. The screen name is the key; the frontend `ConstantDef`/`Spec` decides what each cell means. Requests keep one JSON object in `cells[0]` with `employeeId`, `employee`, `code`, `snap` (org snapshot), `values`, `route`, `level`, `approvals`, `status`.
3. **`setting_values`** for per-screen key/value settings; JSON grids are stored as strings and decoded by the service (`payroll.settings`).

## Key patterns

- **Declarative screens.** `src/data/screens.ts` holds the menu as a tab-separated table. `CatalogPage` dispatches a section id to a component. Lists are `ConstantDef`s rendered by `CatalogTable`; request screens are `Spec`s rendered by `RequestPage`. Add a list or request by adding a definition, not a page.
- **Services own rules, endpoints own HTTP.** Endpoints validate, check permission, call a service, `audit.record`, commit. Rules live in `backend/app/services/*.py` with a module docstring that states them.
- **Imports are idempotent.** Every importer replaces only rows carrying its own `source` label or created by it, and never touches hand-corrected data (`source` in `amend`, `request`, `upload`).
- **Approval chains.** Saved under settings screen `approval-chains`; resolved into `route` on request creation; `requests.py` decides who may act. Side effects after approval live in `services/*.apply_approved` and the frontend `EFFECTS` map in `src/lib/requests.ts`.
- **Permissions as data.** `verb:resource` strings; templates and per-employee overrides stored in `role_templates` and `employee_permissions`; the login role is derived, never set by hand.
- **Attendance engine.** `services/attendance.py`: shift of a day = override, else schedule template day, else none; `evaluate()` gives status and flags; `refresh_status` persists them on `attendance_days`.
- **Payroll engine.** `services/payroll.py`: `calculate()` builds a `Slip` from salary setup, payroll setup settings, per-employee lists, approved requests and Attendance Close figures; `run()` writes payslips.
- **Reports registry.** `@report("id", ...)` decorators in `services/reports.py`; `GET /reports/{id}` builds a `Ctx` (employees matching the filters, toggles, extras) and returns `Result(title, columns, rows)`.
- **Background work.** Only the device sync thread (`device_sync.start`) and the mailer thread; both daemon threads, both skipped under tests.

## Build and deploy shape

- Development: two processes (uvicorn 8000, Vite 5173) with Vite proxying `/api`.
- Production (planned, not done): `npm run build` to `dist/`, served by nginx or CloudFront; uvicorn behind gunicorn; MySQL on RDS; `/api` routed to the backend. See [09-setup.md](09-setup.md) and [14-roadmap.md](14-roadmap.md).

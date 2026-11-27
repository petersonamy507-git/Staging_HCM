# 09. Setup, run, build, test, deploy

Read this when: you set up a machine, start the servers, run tests, apply migrations or load data.
Skip it when: the servers are already running and you only need code details.

Everything below runs in PowerShell from `D:\flowhcm` unless stated. Paths are Windows paths; the project was built on Windows 11.

## Prerequisites

- Node.js 20+ and npm.
- Python 3.11+ (developed on 3.13). The virtual environment is `backend\.venv`.
- MySQL 8.0 reachable at `DB_HOST:DB_PORT` (local in development). Database name `InovioHCM` (the live one is `inoviohcm`, MySQL on Windows is case-insensitive).

## Environment variables (`backend/.env`, never committed)

Defined in `backend/app/core/config.py` (class `Settings`). Copy `backend/.env.example` to `backend/.env`.

| Variable | Purpose | Example |
| --- | --- | --- |
| `APP_NAME` | Shown in `/health` and the API title | `InovioHCM` |
| `APP_ENV` | `development`, `staging` or `production` | `development` |
| `DEBUG` | Debug flag | `false` |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | MySQL connection for the application account | `127.0.0.1`, `3306`, `InovioHCM`, `inoviohcm_app`, `<secret>` |
| `DATABASE_URL` | Full SQLAlchemy URL that overrides `DB_*`. Tests set `sqlite+pysqlite:///:memory:`. When set, the device sync thread does not start | `mysql+pymysql://user:pass@host:3306/InovioHCM?charset=utf8mb4` |
| `JWT_SECRET` | Token signing key, at least 32 characters | output of `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `JWT_ALGORITHM` | Default `HS256` | `HS256` |
| `ACCESS_TOKEN_MINUTES` | Login token lifetime | `60` |
| `REMEMBER_TOKEN_DAYS` | Lifetime with "Remember me" | `30` |
| `CORS_ORIGINS` | Comma separated browser origins | `http://localhost:5173,http://localhost:5174` |
| `DEVICE_SYNC_MINUTES` | Minutes between biometric device reads; `0` = only on Sync Now | `5` |
| `AI_PROVIDER`, `OPENAI_API_KEY`, `AI_MODEL`, `AI_BASE_URL`, `AI_TIMEOUT_SECONDS` | Optional: a language model for the HR Assistant. Empty `AI_PROVIDER` = OpenAI when `OPENAI_API_KEY` is set; `none` turns it off. Without a key the assistant works on its built-in rules. The key stays in `.env`, never in the browser or a log | `openai`, `sk-...` (you enter it), `gpt-4o-mini`, `https://api.openai.com/v1`, `15` |
| `GATEWAY_ONLY` | `true` in production: a direct call to `/api/v1` is refused unless it comes through the encrypted gateway (`POST /api/v1/g`, which the web app's production build uses) or carries the developer's token, so only the developer's browser shows readable calls. Needs https (or localhost) in the browser. Biometric device pushes are exempt. Default: on when `APP_ENV=production`, off otherwise (set `GATEWAY_ONLY=false` or `true` to force it); with it on `npm run dev` stops working, use `npm run build` and `npm run preview`. |
| `DEFAULT_USER_PASSWORD` | `123`: the password a new login gets for an employee on the User role when none is typed. Empty turns it off. Only this default skips the password strength rule. |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT` | Database connections per server process: 25 + 25 extra, wait 10 s. Cover the 40 worker threads so a thread never waits for a connection, and keep `(size + overflow) x workers` under MySQL's `max_connections` (151 by default). Found with the stress test, see `19-stress-testing.md`. |
| `MAX_CONCURRENT_REQUESTS` | Requests worked on at once per process (default 80); the next gets `503 busy` and `Retry-After` at once instead of queueing without limit. `/health` and the biometric devices' push are never refused. 0 = no limit. |
| `SESSION_COOKIE_SECURE` | Forces the `Secure` mark of the session cookie. Unset: Secure in production and whenever the request came over https. Set `true` behind a TLS proxy on a server that does not run with `APP_ENV=production` | unset |
| `DEVICE_NETWORKS`, `DEVICE_PORTS` | Where biometric devices may be: networks a device address must be in (empty = anything but the server itself, link-local and reserved addresses), and the ports a device on the company network is read on | empty, `4370` |
| `TRUST_FORWARDED_FOR` | `true` only behind a reverse proxy that sends `X-Forwarded-For`: System Logs then show each visitor's own IP instead of the proxy's | `false` |
| `APP_TIMEZONE`, `CHAT_RETENTION_HOURS` | Time zone for "yesterday" / "next Monday" in the HR Assistant, and how long chats are kept | `Asia/Karachi`, `24` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`, `APP_URL` | Optional email copies of notifications. Empty `SMTP_HOST` turns email off | `smtp.example.com`, `587`, ..., `true`, `https://hcm.example.com` |
| `SEED_ADMIN_EMAIL`, `SEED_ADMIN_NAME`, `SEED_ADMIN_PASSWORD` | Read only by `scripts/seed.py` for the first super administrator | `muhammad.umair@inoviotech.com`, `Muhammad Umair`, `<secret>` |
| `MYSQL_ADMIN_USER`, `MYSQL_ADMIN_PASSWORD` | Shell variables for `scripts/init_db.py` only | `root`, `<secret>` |
| `VITE_BACKEND_URL` | Frontend dev/preview proxy target (shell variable, read by `vite.config.ts`) | `http://127.0.0.1:8000` |

## Install

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
cd ..
npm install
```

Backend packages (`backend/requirements.txt`): fastapi, uvicorn[standard], sqlalchemy 2, alembic, pymysql, cryptography, pydantic 2, pydantic-settings, email-validator, bcrypt, PyJWT, python-multipart, pytest, httpx, openpyxl, pyzk.

Frontend packages (`package.json`): react 19, react-dom 19, react-router-dom 7; dev: vite 6, typescript 7, @vitejs/plugin-react 5, playwright (used only by the screenshot scripts in `scripts/`).

## Database

```powershell
cd backend
$env:MYSQL_ADMIN_USER = "root"; $env:MYSQL_ADMIN_PASSWORD = Read-Host "MySQL admin password"
.\.venv\Scripts\python.exe scripts\init_db.py        # creates the database and a least-privilege account, never drops
Remove-Item Env:MYSQL_ADMIN_PASSWORD
.\.venv\Scripts\python.exe -m alembic upgrade head    # apply all migrations (11 so far, latest a3c8d1e6f9b2)
.\.venv\Scripts\python.exe scripts\seed.py            # idempotent baseline data + first super admin
```

- The application never runs migrations at startup. After a model change: `alembic revision --autogenerate -m "describe change"`, review the file, then `alembic upgrade head`.
- `alembic check` verifies the models match the migrated MySQL schema.
- Back up before any production migration: `mysqldump --single-transaction --routines --default-character-set=utf8mb4 -u <admin> -p InovioHCM > backups\InovioHCM-<date>.sql`.

## Run

Terminal 1 (backend, API docs at http://127.0.0.1:8000/docs, health at `/health`):

```powershell
cd D:\flowhcm\backend; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Terminal 2 (frontend at http://localhost:5173, proxies `/api` and `/health` to the backend):

```powershell
cd D:\flowhcm; npm run dev
```

- Restart the backend after any Python change. Vite reloads the frontend by itself. If Vite reports "does not provide an export named ...", restart it (stale module).
- `.claude/launch.json` defines preview servers `backend` (8000), `frontend` (5173), `sandbox-api` (8001, SQLite) and `sandbox-web` (5174) for the Claude desktop browser pane.
- Sign in with the seeded administrator. Employee logins use the User Name (email) and, in the current data, the password `123` (set on the owner's instruction; change before production).

## Build

```powershell
npm run build          # tsc --noEmit then vite build -> dist/
npm run preview        # serves dist/ on 4173 with the same proxy
```

## Test

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend -q      # ~5 minutes, in-memory SQLite
npx tsc --noEmit                                               # frontend type check
cd backend; .\.venv\Scripts\python.exe -m alembic check        # schema drift against MySQL
```

See [10-testing.md](10-testing.md).

## Load FlowHCM exports

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\import_xlsx.py <file.xlsx> [...] --dry-run
.\.venv\Scripts\python.exe scripts\import_xlsx.py <file.xlsx> [...]
```

The workbook kind is detected from its layout. Order: employees, leave-quota, leave-balance, work-schedule, then the report kinds (shift-list, payroll-summary, payroll-disbursement, salary-sheet, salary-change, attendance-detail, payroll-comparison). Details in [06-logics/imports.md](06-logics/imports.md). Workbooks hold personal data: keep them out of the repository.

## Deploy

Nothing has been deployed. The README gives an AWS checklist (RDS MySQL 8, secrets in Secrets Manager or SSM, uvicorn behind gunicorn on EC2/ECS with `APP_ENV=production` and `DEBUG=false`, `dist/` on S3 + CloudFront or nginx with `/api` routed to the backend, TLS at ALB or CloudFront, release order: back up, `alembic upgrade head`, start, check `/health`). [UNKNOWN: the real hosting target, domain and who deploys.]

## Git

- Remote `origin`: https://github.com/petersonamy507-git/FlowHcm_Inovio.git.
- Work happens on `staging` / `staging2`; pull requests target `main`. Commit and push only when the owner asks.

### Security settings for a deployment
Set `APP_ENV=production` (turns off `/docs` and `/openapi.json`), `TRUST_FORWARDED_FOR=true` behind the proxy, and have the proxy add TLS, `Strict-Transport-Security`, a `Content-Security-Policy` that allows only the site itself, and a body limit (`client_max_body_size 12m`). The backend already sends `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and `Cache-Control: no-store` on `/api`. See `18-security-review.md`.

## Page security headers and the dependency lock (2 Nov 2026)
- The web server that serves `dist/` must send the headers `vite.config.ts` defines as `pageHeaders` (`Content-Security-Policy` with only `'self'` plus the Google Fonts hosts, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`); `npm run preview` sends them, so try the production build there (port 4173) before the real server. Behind a dev tunnel Vite may refuse the host: run preview with the tunnel's name allowed.
- `backend/requirements.lock.txt` holds the exact versions in use (`pip freeze`); install from it for a repeatable server. Run `pip-audit -r backend/requirements.lock.txt` before each release (last run 2 Nov 2026: no known vulnerabilities).
- A development server (`npm run dev`) is open (inspector and readable calls) only when opened as `localhost` / `127.0.0.1`; opened through a tunnel or the PC's network address it blocks the inspector like production, and uses the encrypted calls where the browser allows (https). Sign in as the developer to see everything from any address.
- Run several server workers in production (`uvicorn app.main:app --workers N`, about one per spare core): one process used 2.3 cores while the machine was 13 to 25% busy, and four workers gave 2.4 times the sustained throughput in the stress test. Compress responses at the reverse proxy (gzip) rather than in the application.
### Database backup
Twice a day (06:00, 20:00) the Windows task "InovioHCM Database Backup" runs `backup-database.ps1` in the folder `Desktop\Database Backcup Dumb`, which writes a compressed `mysqldump` of `InovioHCM` to the `dumps` folder there and keeps 14 days. Restore: `gzip -dc <file>.sql.gz | mysql -u <user> -p InovioHCM` (into an empty database). Re-create the task with `install-schedule.ps1`. The dumps hold personal and salary data: keep the folder private.

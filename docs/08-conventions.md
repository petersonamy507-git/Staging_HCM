# 08. Conventions

Read this when: you write or review any code in this repository.
Skip it when: you only read data.

## Naming

| Thing | Convention | Example |
| --- | --- | --- |
| Backend modules | one concern per file in `services/`, snake_case | `services/bank_advice.py`, `services/report_import.py` |
| Endpoint files | one router per menu area, prefix in `APIRouter(prefix=...)` | `endpoints/access.py` → `/access/...` |
| Permissions | `verb:resource`, verbs `read write delete approve`, resources from `core/permissions.RESOURCES` | `approve:attendance`, `write:access` |
| Record screens | `constant-<id>`, `catalog-<id>`, `org-<id>`, `payroll-<id>`, `req:<screen>`; ids kebab-case | `catalog-shift`, `org-biometric-device`, `req:leave-request` |
| Setting screens | `<area>-<name>` or `payroll-setup:<setup name>` | `attendance-general`, `approval-chains` |
| Import batch labels | `<kind>:<yyyy>-<mm>` in `source` | `work-schedule:2026-09`, `attendance-detail:2026-09` |
| Frontend components | PascalCase file = main export; screens in `components/pages`, shared widgets in `components/ui` | `EmployeeRolePage.tsx`, `PermissionMatrix.tsx` |
| Frontend data files | camelCase, one definition list per area | `payrollCatalogs.ts`, `orgCatalogs.ts` |
| Tests | `test_<area>.py`; test names are sentences | `test_a_night_shifts_punches_stay_on_the_day_it_started` |
| Migrations | `yyyymmdd_<rev>_<short_description>.py`, additive | `20261024_a1c4e8f2b9d0_role_templates_and_employee_permissions.py` |
| Shift names | FlowHCM style `HHMM AM HHMM PM` | `0900 PM 0600 AM`; `OFF` for a day off |

## Code style

- Python: type hints everywhere, `from __future__ import annotations`, long lines are accepted (the codebase runs to 200+ columns), f-strings, `Decimal` for money (`payroll.money`, `r2`), dataclasses for engine results (`Shift`, `Plan`, `DayResult`, `Slip`).
- Every service module starts with a docstring that states the business rule in plain words. Comments explain *why* and quote the HR rule; they never restate the code.
- TypeScript: single quotes, no semicolons, 2-space indent, `const` arrow helpers, explicit prop types inline. Long JSX lines are accepted.
- CSS: one file `src/style.css`, CSS variables on `:root`, section comments per screen, theme tokens `--navy`, `--teal`, `--accent`. Sticky table headers use `th` z-index 4/5/6; scrolling cards use `.card-body.scroll { padding-top: 0 }`.
- Text shown to people: full sentences, no jargon, no em dashes. Error messages say what to do ("For a night shift set Date Out to the next day.").

## Backend patterns

1. **Endpoint shape**: validate with Pydantic, check permission with `require(...)` or `access.allows(actor, ...)`, call a service, `audit.record(db, actor, action, resource, resource_id, detail)`, `db.commit()`, return a Pydantic model or plain dict.

```python
@router.put("/templates/{name}")
def set_template_permissions(name: str, body: PermissionsIn, actor: User = Depends(_manager), db: Session = Depends(get_db)) -> dict:
    ...
    audit.record(db, actor, "update", "role_template", name, {"permissions": permissions, "logins_changed": changed})
    db.commit()
    return _template_out(db, name, _counts(db))
```

2. **Permissions**: never read `user.role` to decide access; use `access.allows(user, "verb:resource")` (the effective set computed in `deps.current_user`). Never set `users.role` by hand; call `access.sync_login_role(db, employee)`.
3. **Generic rows**: read `ListRecord` with `screen == ... and is_deleted.is_(False)`; cells are positional and documented at the point of use (`# cells [name, code, start, end, minStart, maxStart, prevDay, nextDay, hasBreak, ...]`). Create them with `ListRecord(screen=..., cells=[...], status="Active", created_by=ACTOR)`.
4. **Imports**: detect the kind from the layout (`kind_of`), find the header row (`header_at(rows, "S#")`), map by header name (`col["EmployeeCode"]`), resolve people with `Employees(db).find(code)` (tolerates leading zeros), replace only your own `source`, return a dict of counts. Add a kind to `HANDLERS` and `ORDER` (`xlsx_import.py` and `report_import.py`).
5. **Dates and times**: ISO text in JSON and profiles, `date`/`Date` in engine tables, `HH:MM` strings for clock times. A night punch's `date_out` is the next day.
6. **Money**: `Decimal`, `Numeric(14, 2)`, `ROUND_HALF_UP`; whole rupees only in the bank file.
7. **Audit everything that writes.** Passwords are never written to the audit log.
8. **Background threads** must be daemon threads and must not start under tests (`DATABASE_URL` set).

## Frontend patterns

1. **Add a list screen** by adding a `ConstantDef` (fields, columns, filters, `addVariants`, `lines`) in `src/data/constants.ts`, `orgCatalogs.ts` or `payrollCatalogs.ts` and pointing `CatalogPage` at `<CatalogTable def={...} />`.
2. **Add a request screen** by adding a `Spec` in `src/data/requests.ts` (id, screen, filters, columns, form fields, `variants`, `exports`, `side`, `reportHref`) and listing its id in `screens.ts`. `RequestPage` renders it; side effects on approval go into `EFFECTS` in `src/lib/requests.ts` or `services/*.apply_approved`.
3. **Call the API** only through `api()`, `apiAll()`, `downloadFile()`, `uploadFile()` in `src/lib/api.ts`. Show failures with `app.notify(failureText(failure, 'fallback'), 'bad')`.
4. **Gate menus** in `src/lib/access.ts` only; the server is the real guard.
5. **Dates**: use `isoDate`, `todayIso`, `addDays`, `endDateOf`, `clock12`, `displayDate` from `src/lib/dates.ts`. Never `new Date().toISOString().slice(0, 10)` (UTC day, wrong in Pakistan early morning).
6. **Native inputs** for dates and times (`type="date"`, `type="time"`); the owner rejected a custom AM/PM dropdown. Show times in 12-hour form with `clock12`.
7. **Logo**: `<Logo />` only (`components/layout/Logo.tsx`): SVG mark plus real text, scales with `font-size`.
8. **Verify in the browser** after every UI change (sign in, open the screen, check the DOM or a screenshot), then `npx tsc --noEmit`.

- A list whose rows can be ticked shows **N selected** beside Show Records (`SelectedCount` / `countOn` in `ui/Feedback.tsx`, or `PageSize`'s `selected` prop); ticked rows are highlighted by one rule in `style.css` (a row holding a checkbox labelled "Select ..."), so a new list needs only the `aria-label`.

## Anti-patterns to avoid

- Running migrations at startup, dropping or recreating the database, editing a migration that was applied.
- Putting secrets in the repo (`backend/.env` is ignored). Printing passwords.
- `overflow: hidden` on scrolling containers (it killed the sidebar scroll once).
- Reusing a generic class name for a new widget (`.switch` collided with the Reports toggles; use a specific name like `.geo-pill`).
- Deleting imported rows outside your own `source`, or overwriting `amend`/`request` attendance days from a device or import.
- Deciding access from the Role Template name string or `users.role`.
- Writing documentation that contradicts `docs/PROJECT_FLOW.md`: update both.
- Large edits through shell heredocs on Windows (quoting breaks); write a small Python patch script or use the editor.

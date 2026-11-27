Add a feature to InovioHCM: $ARGUMENTS

Work in this order and do not skip steps.

1. Read first: `CLAUDE.md`, `docs/12-status.md`, `docs/13-known-issues.md`, the module file in `docs/06-logics/` for the area, and `docs/PROJECT_FLOW.md` section 5 if a business rule is involved. If a FlowHCM screenshot or workbook was given, that is the specification; copy its labels, field order and defaults exactly.
2. Check `docs/05-api.md` and `docs/04-data-model.md` for existing endpoints and columns before adding new ones. Prefer a `list_records` screen or a `SettingValue` screen over a new table unless an engine computes on the data.
3. Backend: rule in `backend/app/services/<area>.py` (module docstring states it), endpoint in `backend/app/api/v1/endpoints/<area>.py` with `require("verb:resource")`, `audit.record`, `db.commit()`. New table: model + `alembic revision --autogenerate`, review, `alembic upgrade head`.
4. Frontend: add a `ConstantDef` (`src/data/constants.ts`, `orgCatalogs.ts`, `payrollCatalogs.ts`) or a `Spec` (`src/data/requests.ts`) and wire it in `src/components/pages/CatalogPage.tsx`; list the screen in `src/data/screens.ts`. Use `api()` from `src/lib/api.ts`, dates from `src/lib/dates.ts`, native date/time inputs, `clock12` for display.
5. Tests: add to the matching `backend/tests/test_<area>.py`; run that file, then `npx tsc --noEmit`. Run the full suite before finishing a large change.
6. Verify in the browser: start the `backend` and `frontend` preview servers, sign in as the seed admin, open the screen, exercise the change, take a screenshot or read the DOM. Restart uvicorn after Python edits.
7. Update docs: `docs/12-status.md` (what is now true), `docs/11-history.md` (dated entry), `docs/07-decisions.md` (if you chose between options), the module file in `docs/06-logics/`, `docs/05-api.md` and `docs/04-data-model.md` for new routes or columns, `docs/PROJECT_FLOW.md` for a changed business rule, `docs/13-known-issues.md` for anything left undone.
8. Report: what changed (file paths), what was verified and how, what was not verified, and whether anything is committed. Do not commit or push unless asked.

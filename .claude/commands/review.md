Review the change in InovioHCM: $ARGUMENTS (default: the current git diff against HEAD).

Check each point and report findings as a list with file:line, the rule broken and the fix. Say "none" for a section with no findings.

1. Conventions (`docs/08-conventions.md`): naming of screens and permissions, service vs endpoint split, `audit.record` on writes, `Decimal` for money, dates via `src/lib/dates.ts`, native date/time inputs, no `users.role` checks, no `toISOString().slice`, no `overflow: hidden` on scroll containers, no secrets.
2. Access (`docs/06-logics/access-roles.md`): every new endpoint has `require(...)` or an explicit `access.allows` check; sensitive data (`profile`, `cnic`, `emirates_id`) stays behind `read:sensitive`; nothing lets a person hand out more than they hold.
3. Module logic (`docs/06-logics/<module>.md`): the numbered rules still hold; night-shift `date_out`, punch grouping windows, import idempotency, approval routing, payslip calculation unchanged unless intended.
4. Data (`docs/04-data-model.md`): new columns have a migration; JSON cell meanings documented at the point of use; no destructive migration.
5. Known issues (`docs/13-known-issues.md`): the change does not reintroduce a listed bug, and intentional behaviours (stray punches dropped, server rejects out-before-in, imports protect hand data) were not "fixed" away.
6. Tests (`docs/10-testing.md`): a test covers the new rule; the "must never break" tests still pass; template count updated if `upload_templates.json` changed.
7. UI parity: labels, field order and defaults match the FlowHCM screenshot or QA list; verified in the browser.
8. Docs: `12-status.md`, `11-history.md`, `07-decisions.md` (if a choice was made), the module file, `05-api.md`/`04-data-model.md` for new routes or columns, `PROJECT_FLOW.md` for rule changes.

Finish with a verdict: ready, ready with small fixes, or not ready, and the commands you ran.

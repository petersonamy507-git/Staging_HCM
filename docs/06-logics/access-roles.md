# Logic: roles, templates and permissions

Read this when: you touch sign-in, permissions, Role Templates or the Employee Role screen.
Skip it when: the change is inside a module that already has its permission.

## Purpose
Decide what each login may do, from the employee's Role Template plus their own grants and revocations, and show and edit that on Employee > Employee Role.

## Where the code lives
- `backend/app/core/permissions.py`: roles, `RESOURCES` (17), `VERBS` (4), `GROUPS` (the screen's grouping), `ALL_PERMISSIONS` (68), `ROLE_PERMISSIONS`, `clean_permissions`.
- `backend/app/services/access.py`: `BUILT_IN`, `FIXED`, `role_for`, `role_from_permissions`, `default_permissions`, `template_permissions`, `overrides_of`, `effective_for_employee`, `permissions_of`, `allows`, `may_hand_out`, `sync_login_role`, `template_names`.
- `backend/app/api/deps.py`: `current_user` sets `user.effective`; `require(permission)`.
- `backend/app/api/v1/endpoints/access.py`: the `/access/*` API.
- `backend/app/api/v1/endpoints/org.py` (`update_employee`): template changes and login sync.
- Frontend: `src/components/pages/EmployeeRolePage.tsx`, `src/components/pages/PermissionMatrix.tsx`, `src/lib/access.ts`.
- Tables: `role_templates`, `employee_permissions` ([04-data-model.md](../04-data-model.md)).

## Inputs
- `employees.role_name` (template name), `role_templates.permissions`, `employee_permissions.granted/revoked`, `users.role`.

## Rules
1. A permission is `verb:resource`. Resources: employee, department, announcement, poll, attendance, leave, record, setting, staffing, request, sensitive, payroll, letter, ticket, user, audit, access.
2. Login roles and their built-in sets: `super_admin` = `*`; `hr_admin` = read/write/delete/approve on every resource except user, audit, access, payrollunlock, plus `read:user` (`datalog` and `lastlogin` are excluded like `audit`); `finance` = employee set plus `read:payroll`, `approve:payroll`; `developer` = read on audit, user, employee, department, record, setting; `employee` = read employee, department, announcement, poll, attendance, leave, request, letter, ticket and write attendance, leave, request, ticket.
3. Built-in templates map to roles (`ROLE_OF_TEMPLATE`): SystemAdmin and System Administrator(Full Access) → super_admin; HREntityCordinator, FirstlineHR, HR Manager(Limited Access) (also the older spelling HR Managers) → hr_admin; AccountsHead → finance; Manager, User, ADMIN, ENTITYHEAD, Subordinate Reporting to a Manager(Limited Access), Manager(Limited Access) and anything unknown → employee.
4. A template with no `role_templates` row has its built-in permissions. A row (created or edited on the screen) replaces them. SystemAdmin and System Administrator(Full Access) are `FIXED`: they cannot be edited.
5. Effective permissions of an employee = template permissions (expanded when `*`) plus `granted` minus `revoked`. For a login without an employee, the login role's set.
6. `permissions_of(db, user)`: base = login role set; if the employee's template has a stored row, base = that row; then apply grants and revocations. So an untouched system behaves exactly as before the feature.
7. The login role follows the permissions: `role_from_permissions` gives super_admin for `*` or all permissions, hr_admin for `approve:request` + `write:employee`, finance for `approve:payroll`, else employee. `sync_login_role` runs after a template edit (for every employee on it), after a per-employee change, after `PUT /employees/{id}` when the template changed and the actor has `write:access`, and on `POST /access/employees/{id}/apply`.
8. Who may manage: `write:access` (super_admin has it; any template can be given it). Viewing needs `read:access` or `approve:request` (HR).
9. Nobody can hand out more than they hold (`may_hand_out`): cloning, template edits (only the added permissions are checked), grants and apply-to-login are refused with 403 otherwise.
10. Nobody can lock themselves out: editing your own template or revoking your own `write:access` is refused with 422.
11. A custom template cannot be deleted while employees use it (409). Deleting a built-in's row resets it to built-in.
12. `PUT /employees/{id}` with a template whose permissions were edited needs `write:access` and `may_hand_out`; otherwise 403. Unedited templates can still be assigned by HR, but the login does not gain access unless the actor has `write:access` (HR assigning SystemAdmin changes the label only).
12a. **Entity Rights** (`services/scope.py`, `employee_permissions.entities`): a login can be limited to one or more entities (Employee Groups such as JD Tech, Ink Blaze), or have All Entities (the default, nothing stored). It is set per employee on Employee > Employee Role > Entity Rights (All Entities, or Only these entities with one box per entity; needs `write:access`) and copied by Copy Role. A limited login sees and works with only the employees of its entities and itself, in full: `current_user` puts the limit on the database session (`scope.install`) and every ORM query of the request is narrowed to those employees and to the rows that belong to them (attendance days, shift overrides, punches, salary, payslips, leave and attendance requests, letters, leave quota / balance, work schedules, tickets), so lists, reports, dashboards, uploads and the HR Assistant all follow it. Checked by hand where a query cannot do it: request rows (`requests._visible`, the employee is inside the JSON), per-employee lists such as `payroll-*` (`scope.visible_record`: the code, or "Name (code)", in one of the first four cells), System Logs (only people in the entities), and creating or moving an employee (`scope.require_group`, 403 for another entity). Handing out entities: a limited login can give only entities it has, never All Entities (403), and only to employees it can see. Entity Rights do not change permissions: they say whose data, the template says what may be done.
12b. **Complete but no Organization Edit rights** is a built-in template (`access.OWN_PERMISSIONS`, set `COMPLETE_NO_ORGANIZATION_EDIT` in `core/permissions.py`): every permission except add / edit, delete and approve on the Organization menu (`record`, `setting`, `staffing`, `announcement`, `poll`) and on the administration resources (`user`, `audit`, `access`). So it can see everything, including the audit log and the roles, and works the people side in full (employees, attendance, leave, payroll, requests, letters, Help Desk, departments), but cannot change the Organization lists or settings, the logins or the roles. Its login role is hr_admin (`role_from_permissions`), but its permissions are the template's, not HR's (`permissions_of` reads `OWN_PERMISSIONS` until the template is edited and saved). SystemAdmin (full access, fixed) is the other rights type of the sheet: All Entities.
13. The Employee Role screen: left menu Employee Role / Copy Role / Role Templates; `Upload Role Excel` (columns EmployeeCode, RoleTemplate; template key `employee-role`); the permission matrix shows 17 rows by 4 verbs, green = granted to this person, red = revoked; Copy Role copies template and own permissions.
14. Frontend gating (`src/lib/access.ts`): HR (`approve:request`) opens everything; `EmployeeRole` opens with read/write:access; a module opens when the account has the HR-side permission of its resource (`MODULE_RESOURCE`); Finance opens payroll approvals, distribution, fund management and payroll reports; everyone else gets the `STAFF` allow-lists.

## Developer login (30 Oct 2026)
- Login role `system_developer` (`core/permissions.SYSTEM_DEVELOPER`): `*`, no employee, no template. The older `developer` role (read-only) is unchanged and is a different, visible role.
- It is hidden: `GET /users`, `/audit-logs` and the three System Logs endpoints leave out its logins and lines unless the caller is a developer (`access.is_developer`); changing, resetting or creating a developer login by anybody else answers 404. Database routes answer 404 to everybody else, the super administrator included. `is_developer` is the one place the login role decides instead of a permission, because the super administrator holds `*` as well (decision 65).
- Screen: Organization > Database (`DatabasePage.tsx`, offered only when `account.role === 'system_developer'`, `canOpen`). Create the login with `python backend/scripts/create_developer.py <email> "<name>"`.

## Sessions and sign-in limits (24 Nov 2026)
- A sign-in token carries `pv` (fingerprint of the password hash) and `tv` (`users.token_version`). `current_user` refuses a token whose `pv` or `tv` no longer matches: a password change or reset, Sign Out, a deactivation and a change of role each end the tokens issued before.
- The browser holds the token in the cookie `inoviohcm_session` (HttpOnly, SameSite=Strict, path `/api`, Secure in production and over https). `deps.cookie_token` accepts it only with `X-Requested-With: InovioHCM` and when `Origin` is absent, one of `CORS_ORIGINS`, or the address the browser asked for: `Host`, `X-Forwarded-Host` behind a proxy that rewrites Host, and through the gateway the outer request's two headers (25 Nov 2026: before, a save from an address outside `CORS_ORIGINS` was answered 401 and the page signed out). `Authorization: Bearer` takes precedence. The gateway forwards the cookie and copies `Set-Cookie` back.
- Failed sign-ins: 5 per e-mail and client address in 15 minutes lock that address out of that e-mail (429); 50 per address lock the address. Counters are in memory, at most `MAX_BUCKETS` (20,000) keys.
- Tests: `tests/test_security_assessment.py` (blocks 3, 4 and 6).

## Edge cases
- Employees imported with an elevated template whose login is still `employee`: the screen shows "login still works with the permissions of an older role" and `in_sync=false`; Apply to the login fixes it. About 20 such employees exist in the live data.
- Old template names saved as `RoleTemplates` records are still listed by `template_names`.
- `HR Managers(Limited Access)` (plural) is accepted for old data.

## Sample
Request `PUT /access/employees/55` body `{"granted": ["read:audit", "read:employee"], "revoked": ["write:attendance", "read:payroll"]}` for a User-template employee → stored `granted = ["read:audit"]`, `revoked = ["write:attendance"]` (the template already gives read:employee and lacks read:payroll). `/auth/me` for that login then lists `read:audit` and not `write:attendance`.

## Tests
`backend/tests/test_access.py` (10).
- What the screens offer (27 Oct 2026): the Employee List shows Add New Employee, Re-Hire, Upload Excel, Send Credentials, Edit, Generate Link and InActive / Blacklist only to logins with `write:employee`, and Export Data only to logins with `read:sensitive` (the server refuses them otherwise); `View Report` of a request page is shown only to those who can open Reports. A refusal that still reaches the person (`Missing permission write:employee`) is shown as a sentence (`You do not have permission to add or change employee records. Ask your HR administrator if you need it.`) by `lib/api.ts`.
- Security (28 Oct 2026): a session token holds `pv`, a fingerprint of the password hash, so a password change or reset ends every older session. A Role Template that carries access (edited on the Employee Role screen, or the built-in "Complete but no Organization Edit rights") is given only by somebody with `write:access` who holds those permissions: on create, update and the employee import. Creating, changing or resetting a login needs the target's permissions to be ones the actor holds. Sign-in is limited per e-mail (5 in 15 minutes) and per client address (50).
- HR Manager and Role Templates (29 Oct 2026, owner request): `HR_MANAGER` (core/permissions.py) = the HR permissions + `read:access` + `write:access`, the built-in permission set of "HR Manager(Limited Access)" (and its alias "HR Managers(Limited Access)") through `access.OWN_PERMISSIONS`. An HR manager can open Employee > Employee Role, make and edit templates and give a template (such as "User") to a new or existing employee; `_check_template_hand_out` still needs `write:access` and that the giver holds every permission of the template, so "Auditor"-type templates (read:audit) stay out of reach. Their login role stays `hr_admin`. Tests in `test_access.py`.
- Entity Rights and uniqueness (29 Oct 2026): the entity limit narrows every ORM query of a limited login (`scope._limit`), so anything that must look at ALL employees to keep a value unique (next employee code, a typed code, a CNIC) uses a Core select on `Employee.__table__.c` (`rehire.next_code`, `org._code_taken`, `data_quality.identity_problem`) and never names an employee the login cannot see. New checks of that kind must do the same.

- Two-factor (2026-11-05): `services/two_factor.py`; roles in `REQUIRED_ROLES`; flow in `endpoints/auth.py` (`/auth/login` returns `mfa_required` / `mfa_setup_required` plus a short `mfa_token`, `/auth/2fa/*`).

- Two-factor set-up (`POST /auth/2fa/setup`): while a set-up is waiting for its first code the same key is returned each time (the user row is locked so two simultaneous calls agree); a new key is made only after Reset or when none is pending. A code is accepted within 30 seconds either side, once.

- The User role has no `write:employee` or `write:user`: it cannot use Edit Employee, change a User Name or set another login's password; it changes its details through Employee Profile / Info Requests. The Employee List page does not open the Edit / Add form for a login without `write:employee`.

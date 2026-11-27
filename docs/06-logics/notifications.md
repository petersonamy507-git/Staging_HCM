# Logic: notifications and email

Read this when: somebody should be told about something, or email copies are needed.
Skip it when: the change has no human recipient.

## Where the code lives
- `backend/app/services/notifications.py` (who hears about what), `services/mailer.py` (SMTP copies), `endpoints/notifications.py` (the bell), table `notifications`.
- Frontend: bell in `src/components/layout/AppShell.tsx`, `src/lib/notifications.ts` (`hrefFor`, `toNotification`), refresh every 60 s and on tab focus in `AppProvider`.

## Rules
0. **Whose bell.** An employee sees only their own notifications (every row belongs to one login; another login's row answers 404). HR hears only about its own entities: "HR" below means `hr_users(db, employee_id)`, the HR logins with All Entities plus those whose Entity Rights (`services/scope.py`) hold the employee's Employee Group, never the HR of another entity. Named route approvers are told whatever their entity. For a login limited to some entities the bell also hides (and does not count) a request to approve that is for somebody outside them (`notifications.visible`), which covers messages sent before this rule and entities changed later.
1. New request → approver(s) of the first level (every approver when parallel); HR when there is no route (roles with `approve:request`).
2. Decision → the requester and the employee it is for, plus the next approver when the route moves on.
3. Announcement → every active login; when the poster is limited to some entities, only the logins of the employees in those entities (`notifications.within`). Poll → the audience, with email when Send Email is Yes.
4. Payslip → the employee when approved or disbursed. Letter → the employee when issued. Help desk → raiser and HR on changes.
5. `kind` is request | decision | announcement | payslip | info; `audience` approver | requester decides which page the link opens (`hrefFor`).
6. Email: nothing is sent while `SMTP_HOST` is empty. Messages are queued on the database session and sent on a background thread only after commit, so a rolled-back request never emails. `APP_URL` is appended so people can open the application.
7. Reading: `POST /notifications/{id}/read`, `read-all`; delete removes one.

## Tests
`backend/tests/test_notifications.py` (5, one for the entity rule), `test_mailer.py` (3).
- Email: every message is queued with the mail server in use at that moment (`mailer.config(db)`: Email Settings first, else `backend/.env`), sent after the commit on a background thread. `GET /mail/status` says whether email is on.

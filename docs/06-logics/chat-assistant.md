# Logic: HR Assistant (employee-level chat)

Read this when: you change the chat popup, what the assistant may do, its tools, its AI settings or its safety rules.
Skip it when: you change the request forms, leave or attendance rules themselves (the assistant reuses them; see [requests-approvals.md](requests-approvals.md), [leave.md](leave.md), [attendance.md](attendance.md)).

## Purpose
A floating chat at the bottom left of every signed-in page. An employee asks in plain words (or presses a quick action) to find a page, read their own attendance, leave balance, requests, profile and holidays, or to apply for leave, file a missing attendance request or an absence request. Writes go through the request engine after an explicit confirmation. It is employee-level only: even a manager, HR or administrator login gets only their own data and the employee tools here (no approvals, payroll, other people, settings or permissions).

## Action inventory (Phase 2)
Every capability is mapped to what already exists. The assistant adds no table other than its own chat state and no business rule of its own, except two small checks in the chat layer (leave overlap, absence date), listed under Gaps.

| Capability (tool) | Existing endpoint / service reused | Parameters (from the person's words) | Validation (existing unless noted) | Permission checked in the tool | R/W | Confirm | Gaps |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `get_my_attendance` | `services/dashboard.ess_overview` (the ESS dashboard) for the month; `services/attendance.evaluate` for one day | `month` YYYY-MM or `day` | pydantic, no other field | `read:attendance` | R | no | "No Data" after the last loaded day, as on the dashboard |
| `get_my_attendance_history` | same, previous month by default | `month` | pydantic | `read:attendance` | R | no | lists days other than present (20 at most) |
| `get_my_leave_balance` | `services/leave.summary` (the Leave Request side panel) | optional `leave_type` | pydantic | `read:leave` | R | no | entitled + carried + compensatory, taken, pending, available |
| `get_my_leave_requests` | rows `req:leave-request` of the login (`requesterId` or `employeeId`) | `status`, `limit` | pydantic | `read:request` | R | no | none |
| `get_my_attendance_requests` / `get_my_absence_requests` | rows `req:attendance-request` / `req:exemption-request` of the login | `status`, `limit` | pydantic | `read:request` | R | no | none |
| `get_my_profile` | the login's `Employee` row (name, code, designation, department, station, reports to, status, joining date, work email) | none | no fields accepted | `read:employee` | R | no | CNIC, bank, salary and the rest of the personal profile are never shown in chat |
| `get_my_holidays` | `gazettedHolidays` records with `leave.HolidayCalendar` (station rule) | none | none | `read:leave` | R | no | Gazetted Holidays is an HR screen, so employees get the dates in chat, not a button |
| `navigate_to_employee_page` | `services/chat_nav.TARGETS` (real routes of `docs/17-routes.md`), same openability as `canOpen` in `src/lib/access.ts` | `target` from a fixed list | enum | per page (`chat_nav.available`) | R | no | the model never supplies a path |
| `create_my_leave_request` | `POST /requests/leave-request` (`validate_request` then `create_request`) | `leave_type`, `from_date`, `to_date`, `duration`, `reason` | `_check_leave` (dates, half/quarter day, working days, policy, balance), approval route, notification, audit; chat adds the overlap check | `write:request` | W | yes | the form's attachment is not supported (a leave type that needs a document is refused with the real message); overlap with the person's own pending or approved leave is checked only here |
| `create_my_missing_attendance_request` | `POST /requests/attendance-request` | `day`, `in_time`, `out_time`, next-day flag, `reason` | `attendance.check_request` / `check_punch` (no future day, out after in), duplicate guard (same AttendanceDate pending) | `write:request` | W | yes | Attendance Type is fixed to the form default "Other" |
| `create_my_absence_request` | `POST /requests/exemption-request` with Flag Type "Absent" | `day`, optional `reason` | duplicate guard (Date + FlagType pending); chat refuses a future day | `write:request` | W | yes | there is no screen called "Absence Request": the real absence workflow is the Exemption Request with Flag Type Absent (the Attendance dashboard counts approved ones as "Exempted Absent Employees"); Exemption Type is fixed to the form default "Other" |
| Not offered | approvals (`PATCH .../decision`), payroll and payslips, other employees, employee create or edit, settings, roles and permissions, letters, help desk actions | | | | | | refused with the standard sentence; the allowlist has no such tool |

## Where the code lives
- `backend/app/services/chat_agent.py`: the conversation. State per login, flows (leave, missing attendance, absence), collect one question at a time, preview, confirm, execute, verify, rate limit, retention.
- `backend/app/services/chat_tools.py`: the allowlist `TOOLS`, pydantic parameters (`extra="forbid"`), read tools, `prepare_*` (validate without saving), `submit` (file and read back), `find_submitted`.
- `backend/app/services/chat_nlu.py`: rule-based understanding (intents, dates in the company time zone, times, leave types, reasons) and the `Interpretation` schema.
- `backend/app/services/chat_ai.py`: the optional language model (provider interface, OpenAI-compatible implementation over HTTPS with `urllib`, no new dependency).
- `backend/app/services/chat_nav.py`: the pages the assistant may point to and who may open each.
- `backend/app/api/v1/endpoints/chat.py`, `backend/app/schemas/chat.py`, model `ChatSession` (`backend/app/models/chat.py`, migration `d9f5a1c6e3b4`).
- `backend/app/api/v1/endpoints/requests.py`: `validate_request` was split out of `create_request` (no behaviour change) so the assistant can validate before asking for the confirmation.
- Frontend: `src/components/chat/ChatAssistant.tsx`, `src/lib/chat.ts`, `.chat-*` rules at the end of `src/style.css`, mounted in `AppShell.tsx`, icons `chat`, `send`, `refresh` in `iconPaths.ts`.

## Endpoints (all `/api/v1/chat`, any signed-in login; what it may do is decided per tool)
`GET /session` (messages, welcome, quick actions this login may use, AI status, retention), `DELETE /session` (New Chat), `POST /messages` `{text, client_id}`, `POST /confirm` `{action_id, digest}`, `POST /cancel` `{action_id}`. The browser never sends an employee, a role, a tool or a "confirmed" flag.

## Response schema
`message {id, role, text, blocks[], at}`; block types: `navigation`, `quick_replies`, `date_picker`, `details`, `table`, `summary`, `result`, `notice`. The page draws each type itself; text is plain text; nothing the model writes is HTML. A navigation button is drawn only when `canOpen` also allows it in the browser.

## Lifecycle of a write
Intent, collect, validate, preview, confirm, authorize, execute, verify, respond.
1. Intent and fields come from the rules, or from the model when one is configured (merged under the rules' own dates and times).
2. Collect: the next missing field is asked, one question at a time (leave type, start date, end date or "Just this day" or a number of days, reason; day, in time, out time, reason; day, optional reason). Quick replies, a native date picker and week buttons ("next week" is never guessed). Existing punches of the day are used and only the missing time is asked. An out time before the in time asks about a night shift unless the planned shift is overnight.
3. Validate: `prepare_*` runs `validate_request` (the form's rules) without saving, and the chat checks (leave overlap, absence not in the future).
4. Preview: a summary card with the working days, balance, warnings. A pending action (`id`, parameters, `digest` = SHA-256 of user, tool, screen and values, 15 minutes) is stored on the server.
5. Confirm: the Confirm button sends `action_id` and `digest`; the word "yes" confirms the latest summary. Any change to a detail (an edit, "change the dates") creates a new action id and digest and marks the old summary "Replaced"; confirming the old one files nothing. Cancel ends it. A wrong digest, an expired or other login's action id files nothing.
6. Authorize and execute: `write:request` is checked again, the request is validated again against today's data (a changed balance gives a new summary), then `create_request` files it with `employeeId` taken from the login and the action id stored on the request (`chatActionId`).
7. Verify: the saved row is read back (screen, employee, action id) before anything is reported. The reply shows the real reference (`Leave Request #912`) and the real status ("Pending, waiting for approval by <approver>", or "Approved" when the chain approves itself).
8. Outcomes: submitted; rejected by validation (the real message); failed (checked that nothing was filed, "Try again"); unknown (neither the save nor the check could be confirmed: "Check status", never a success claim). A second confirm, a retry or a double click returns the first result; `find_submitted` looks the action id up before any second filing.

## Security
- Identity: the JWT only (`current_user`); every tool checks its `verb:resource` with `access.allows`; `users.role` is never read.
- Own data only: tools take no employee argument (pydantic `extra="forbid"`); `_me` is the employee linked to the login; read queries filter on the login; a forged `employee_id` in a body or tool call is ignored or refused.
- The model reads text and returns an `Interpretation` (fixed intents, typed fields); unknown keys are dropped; `confirm` and `cancel` from the model are ignored; it never names a tool, a route, an employee or an id. The system prompt is not a security control: the allowlist, permissions and confirmation are enforced in code. Only the person's own messages, the date, the leave type names and the last four messages are sent to the model, never data read from the database about others.
- Out of scope (payroll, salary, approvals, other people, settings, permissions, "ignore your instructions", ...) is refused by rules before any model or tool, with: "I'm sorry, I can only assist with employee-level functions available to your account. This action requires additional permissions." (audited as `chat_refused`, no message text stored).
- Text typed into a request (reason) is cleaned (control characters and tags removed, 250 characters) and shown only as text.
- Audit: `chat_submit` (request id, action id), `chat_cancel`, `chat_refused`, plus the request engine's own `create request`. Message text is not audited and no password or key is logged; provider errors log only the HTTP status.
- Rate limit: 30 messages and 15 confirm or cancel calls per login per 5 minutes (429 with a sentence).
- Retention: one conversation per login in `chat_sessions`, purged after `CHAT_RETENTION_HOURS` (24); New Chat clears it; the popup says so.
- Errors: no stack trace is ever returned; an unexpected failure says nothing was changed.

## Configuration (`backend/.env`, see `docs/09-setup.md`)
`AI_PROVIDER` (empty = openai when a key is set, `openai`, or `none`), `OPENAI_API_KEY`, `AI_MODEL` (default `gpt-4o-mini`), `AI_BASE_URL`, `AI_TIMEOUT_SECONDS`, `APP_TIMEZONE` (Asia/Karachi), `CHAT_RETENTION_HOURS`. With no key, or when the provider fails, the rules answer and the popup header says "basic understanding" with a banner.

## Tests
`backend/tests/test_chat.py` (45): authorization (own data only, forged ids, allowlist, privileged logins, protected endpoints, missing permission, cross-login action), navigation (real routes, openable pages only), reads, the three flows over several turns, validation rejections, confirmation, edit invalidation, cancel, double confirm, lost response, failure before saving, unknown outcome, expiry, changed balance, injection, rate limit, retention, no trace, the model (fake provider), degraded mode, dates. The test suite sets `AI_PROVIDER=none` so no test calls a model.

## Known gaps
- The live OpenAI call was not verified here (the key on this machine answered HTTP 401); the request is the standard chat completions call with JSON output. Failure is handled (basic understanding) and tested with a fake provider.
- Leave attachments are not supported in chat (a leave type needing a document is refused with the real message; use the Leave Request page).
- Overlapping leave is checked only in the chat; the form itself does not check it.
- No push of the result: the person sees it in the chat and in the request lists and the approver is notified by the request engine as for the form.
- Working days for "3 days from Monday" count Monday to Friday only; holidays are applied by the real check and shown in the summary.
- Only English is understood by the rules.

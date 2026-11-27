# Logic: Help Desk

Read this when: you change tickets, comments, confidentiality or the HR queue.
Skip it when: the change is elsewhere.

## Where the code lives
- `backend/app/api/v1/endpoints/helpdesk.py` (all rules live here), tables `tickets`, `ticket_comments`; notifications via `services/notifications.py`.
- Frontend: `src/components/helpdesk/HelpDesk.tsx` (`RaiseIssue`, `TicketList` with `all` for HR).

## Rules
1. Categories: HR Query, Payroll / Salary, Attendance, Leave, Employee Data, Letters / Documents, Grievance / Complaint, IT / Equipment, Other. Priorities: Low, Normal, High, Urgent. States: Open, In Progress, Resolved, Closed.
2. Any login with `write:ticket` raises a ticket; `ref_no` is `HD-<year>-NNNN`.
3. A Grievance / Complaint is always confidential; confidential tickets are visible to HR (`approve:ticket`) and the raiser only.
4. Non-HR see their own tickets; HR sees the queue, `summary` (counts, overdue, average days to resolve) and may assign, change priority and state, and write internal notes (`internal = true`, hidden from the raiser).
5. A ticket still open after 5 days is flagged overdue.
6. Raiser and HR are notified of new comments and state changes.

## Sample
`POST /helpdesk/tickets` `{"category": "Grievance / Complaint", "subject": "...", "description": "...", "priority": "High"}` → 201 with `confidential: true`, `ref_no: "HD-2026-0001"`.

## Tests
`backend/tests/test_letters_helpdesk.py`.

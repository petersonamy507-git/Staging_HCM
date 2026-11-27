# Logic: letters

Read this when: you change letter templates, issuing, letter requests or the confirmation letter.
Skip it when: the change is elsewhere.

## Where the code lives
- `backend/app/services/letters.py` (templates in `catalog-letter-template`, fill, issue, `after_employee_change`), `services/letter_defaults.py` (16 seed templates with `{{placeholders}}`), `endpoints/letters.py` (`/letters/*`), letter requests `req:letter-request` (default chain HR).
- Frontend: `src/components/letters/IssueLetter.tsx`, `LetterTemplates.tsx`, `LettersRegister.tsx` (HR register or `mine`), `LetterView.tsx` (`printLetter`).
- Table `letters`.

## Rules
1. A template row is `[name, subject, body, extra inputs, category, can employees request it (Yes/No)]`; an empty catalog is seeded from `letter_defaults`. HR edits wording in Letters > Letter Templates.
2. Placeholders: `{{company}} {{today}} {{ref_no}} {{name}} {{father_name}} {{code}} {{cnic}} {{designation}} {{department}} {{station}} {{joining_date}} {{manager}} {{gross_salary}} {{signatory}}` plus the template's extra inputs (`Effective Date` → `{{effective_date}}`). `company` is the employee group (entity).
3. Preview reports `missing` placeholders. Issue needs `write:letter`; statuses Draft → Issued or Cancelled; `ref_no` unique.
4. Employees see only letters issued to them and may request employment, bank, salary and visa letters (`requestable` kinds); approval of the request issues the letter (`source = request`).
5. The confirmation letter is drafted automatically when probation ends and the status changes (`source = auto`).
6. Signed by the Head of HR, printed copy; the reference number is kept for audit. Print opens the letter alone.
7. Notifications: the employee is told when a letter is issued (email copy when SMTP is set).

## Tests
`backend/tests/test_letters_helpdesk.py` (6).

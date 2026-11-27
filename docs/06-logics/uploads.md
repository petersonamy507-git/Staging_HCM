# Logic: Excel upload templates and parsing

Read this when: a screen gets an Upload Excel button, or a template's columns change.
Skip it when: the file is a FlowHCM export (see [imports.md](imports.md)).

## Where the code lives
- `backend/app/data/upload_templates.json`: 30 templates (advance-salary, allowance, area, attendance-request, bonus, city, deduction, designation, employee-asset, employee-dependant, employee-education, employee-exit, employee-specific, employee-work-history, leave-request, loan-request, multiple-shift, opening-pf, overtime-request, profit-fund, provident-fund, province, recurring-allowance, recurring-deduction, rehire, reimbursement, salary-changes, worksheet, department, employee-role) plus `_grids` (attendance-register, unschedule-employee and other date-range grids).
- `backend/app/services/upload_templates.py`: `registry`, `template_keys`, `build_template(key)`, `build_grid(key, start, end, rows)`, `read_table(name, content)`; limits `MAX_BYTES` 8 MB, `MAX_ROWS` 5000, `MAX_COLUMNS` 120, `MAX_GRID_DAYS` 62.
- `endpoints/uploads.py`: `/uploads/templates`, `/uploads/templates/{key}`, `/uploads/parse`.
- Frontend: `src/lib/uploads.ts` (`readTable`, `downloadTemplate`, `headerKey`, `tableRecords`), `GridUpload` in `src/components/attendance/Shared.tsx`, `UploadSpec` on request specs.

## Rules
1. A template entry has `file`, `title`, `columns`, `options` (dropdown lists written as Excel data validation) and one neutral `sample` row. The header row is styled and frozen.
2. `POST /uploads/parse` reads the first sheet of an .xlsx or a .csv into text rows (dates as yyyy-mm-dd, times as HH:MM) and stores nothing; the screen maps rows onto its own records by `headerKey` (lower case, no spaces or punctuation).
3. Rows that cannot be used are listed back to the person, never dropped silently.
4. Adding a template: add the JSON entry and raise the count in `tests/test_uploads.py::test_every_template_downloads_with_its_columns_and_dropdowns` (now 30).
5. `employee-role` template: columns `EmployeeCode, EmployeeName, RoleTemplate` with the 12 template names as the dropdown.
6. Request-screen uploads (`UploadRequests` in `RequestPage.tsx`) file one request per row with `uploaded: true`, which approves it at once for a login that may approve requests (see requests-approvals.md rule 14). A `deduction` row with `Amount` 0 and a `Count` of days gets its Amount from the days (payroll.md item 21).

## Tests
`backend/tests/test_uploads.py` (7).
- Security (28 Oct 2026): `services/safe_zip.py` refuses a workbook whose zip parts are huge or compress more than 100 times (a zip bomb) before openpyxl opens it, in `read_table` and `read_rows`; `/uploads/parse` parses in a worker thread; exported workbooks store text starting with `=` as text. Every request over 12 MB (Content-Length) is refused by the middleware in `main.py`.

## Content checks (24 Nov 2026)
- `.xlsx` / `.xlsm`: `safe_zip.is_workbook` (zip signature, `[Content_Types].xml` and `xl/workbook.xml` present) before anything is parsed, then `safe_zip.check_workbook` (parts, unpacked size, ratio, and no part with `<!DOCTYPE`, `<!ENTITY` or UTF-16: Excel writes none of these). `defusedxml` is in the requirements; openpyxl uses it when installed.
- `.csv`: `upload_templates.text_of` refuses content with a zip header or zero bytes in its first 4 KB.
- Any other extension is refused. Uploads are parsed in memory and never stored or served.
- Tests: `test_a_workbook_with_a_doctype_or_entities_is_refused_before_it_is_parsed`, `test_a_file_is_read_by_its_content_not_its_name` (`tests/test_security_assessment.py`).

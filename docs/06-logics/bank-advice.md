# Logic: bank advice (UBL IBFT file) and final disbursement import

Read this when: Finance needs the salary upload file, or a disbursement workbook must be loaded.
Skip it when: the payslip amounts themselves are wrong (see [payroll.md](payroll.md)).

## Where the code lives
- `backend/app/services/bank_advice.py`: `_company`, `label_of`, `build(db, year, month, employees, group, label, entity)`, `to_csv`, `HEADER` (15 columns).
- `backend/app/services/report_import.py`: `import_payroll_disbursement` (kind `payroll-disbursement`, detected by a "Processing Entity" header).
- Endpoints: `GET /payroll/bank-advice`, `GET /payroll/bank-advice/file`, `POST /payroll/upload`.
- Frontend: `BankAdvicePanel` inside `ProcessSalaryDistribution` in `src/components/payroll/PayrollRuns.tsx` (month, year, employee group, processing entity dropdown, remarks label, preview, download).

## Rules
1. Only approved, not held `Salary` payslips of the month with a bank account and a positive net are paid. Others are listed in `skipped` with the reason (salary on hold, no bank account, cheque / PSEB / cash payments, unknown bank).
2. Filters: employee group, organisation filters, and processing entity (`processing_entity(employee, salary)` case-insensitive).
3. Line layout (UBL upload): `Company Account No, Customer Unique ID, Remittance Type, Sender Name, Local Amount, Beneficiary Name, Beneficiary Account No, Beneficiary Bank Code, Beneficiary Bank Name, Beneficiary Email ID, Beneficiary Mobile Number, Remarks, UBP Consumer No, UBP Company Code, UBP Bill Nick`.
4. Company account and name come from the Bank Branch constant row whose name contains "inoviotech" (account 285645785); sender name `INOVIOTECH PRIVATE LIMITED`.
5. Unique id `yyyymmdd-Payroll-NNN` (today's date, 3-digit counter). Remittance type `FT` for UBL, `IBFT` otherwise. UBL 13-digit accounts are written as the last 9 digits. Bank codes: UBL 86, HBL 54. Amount = whole rupees, `ROUND_HALF_UP`.
6. Remarks = `<label> Salary (Sep-26)`; the label defaults to the group's first word (e.g. "Synexio").
7. CSV is UTF-8 with BOM; file name `IBFT-Payroll<Month>-<yy>-<yyyymmdd>.csv`.
8. **Final disbursement import**: marks payslips disbursed when the last column says "Processed on dd.mm.yyyy", holds those whose bank cell says "(HOLD)", stores `lines["disbursement"] = {entity, status, method, date}`, fills blank bank fields in `employee_salaries.details` (bank, branchCode, accountNo, accountTitle, employer fields, paymentMethod, processingEntity) and sets `employees.profile["ProcessingEntity"]` when empty. Net differences over 1 rupee are reported.

## Sample
Reference file `IBFT-PayrollSeptember-26-20261013-1.csv`: 45 lines, 43 FT to UBL and 2 IBFT to HBL, remarks "Synexio Salary (Sep-26)". Our build for the Synexio group reproduced 36 lines; the rest belong to other groups or entities.

## Tests
`backend/tests/test_payroll_bank.py`.
- Company account (29 Oct 2026): the Bank Branch rows now carry the branch (UBL Ameen) in the branch name and the company in the account title, so `_company` looks for "inoviotech" in the account title as well as the branch name (older rows) and uses that title as the sender name.

## IBFT bank codes and employee bank details (30 Oct 2026)
- Upload Payroll has two more kinds. **IBFT Bank Codes** (`bank-codes`, columns `nift_bank_code`, `bank_name`) fills Organization > Constant > Employee Bank (name and code): a bank already listed is matched by name whatever the word order or "Limited" (`report_import.bank_key`) and gets the code, a new one is added; UBL's own entry keeps its number. The bank file reads that list (`bank_advice.bank_codes`): UBL and HBL are written as before, any other bank by its listed name and code (an unlisted bank still has a blank code). **Employee Bank Details** (`employee-bank-details`, the finance "Employees & Employer" workbook, one sheet per company, the header row repeated on each sheet) sets per employee the bank, branch code, account number, account title, payment method and the employer's bank, branch, account and title on the salary details, and Bank / Account # / Account Title / Branch Code on Employee information > Bank Information. The file is the newer source: what it says replaces what is stored (blank cells change nothing); the employer's bank is written as the Employer Bank constant names it ("United Bank Limited" for the file's "UBL") and the branch as the Bank Branch label "<branch> - <account title>" (`branch`), so Salary Setup shows them in its Employer's Bank and Branch lists (the reports still print UBL); an employee without a salary setup gets the Bank Information only; a code that is not an employee is listed and skipped. Both are idempotent. The upload page takes .xlsx only: an old .xls must be saved as .xlsx first.
- Loaded live on 30 Oct 2026: 42 banks added and 4 codes set (49 banks now); 714 employees updated, 100 values replaced (mostly cheque or PSEB entries that now have a UBL account number, and the employer branch name "Inoviotech Private Limited" that is now "UBL Ameen"), 8 employees without a salary setup got the Bank Information only, and employee code 50053 (Syed Muhammad Hadi, sheet Employer Inoviotech) is not in the system. The code "6666_" (NRSP) in the bank list is loaded as the file gives it.

## Salary Advice formats: IBFT and FT sheets (31 Oct 2026)
- Salary Advice > Format lists `Default Format`, `IBFT Sheet Format`, `FT Sheet Format` and `IBFT & FT Sheet Format` (2 Nov 2026: both sheets in one table, IBFT lines first, each type numbered from 001; downloads as `IBFTandFTSheetFormat.csv`; the bank still takes them as two files). A sheet is empty until the month's payslips are Approved: the note says how many are still Pending and that they are approved in Payslip Approvals (Save alone leaves them Pending unless the chain is Auto Approved). The two sheets are the bank's upload files split the way the bank takes them: FT (payments to UBL accounts, bank code 86) and IBFT (every other bank, with its code from Employee Bank). Each has the same 15 columns every time, in the bank's order (Company Account No, Customer Unique ID, ... UBP Bill Nick), and its own numbering `<date>-Payroll-001`.
- They are built by `bank_advice.build(..., kind)` from the same people the form selects (month, Payroll Setup, Employee Group, bank filters); the Excel button downloads the CSV (`GET /reports/{id}/csv`), not a workbook.
- Test: `test_salary_advice_formats_give_the_ibft_and_ft_sheets_the_bank_takes`.
- The sheets only include **approved** payslips (like the bank advice file). The default Salary Advice letter also lists Pending ones, so a month whose payroll is not saved gives a letter but an empty sheet; the note under the table says how many payslips are Pending and to Save the payroll first.

## Formula guard (24 Nov 2026)
`bank_advice.table_csv` writes every cell through `safe_zip.csv_text`: a text that starts with `=`, `+`, `-`, `@`, a tab or a line break gets a leading apostrophe, so Excel shows it as text; a plain number (`-1,250.50`, `+92300`) is left as it is. Account numbers, amounts and the unique ID start with a digit, so the layout of a normal file does not change. The allowance change export uses the same guard. Test: `test_csv_cells_that_would_run_as_a_formula_are_written_as_text`.

## Habib Bank is written in full (26 Nov 2026)
- Stored and shown as `Habib Bank Limited`: `employer_banks.employee_bank` is applied by the Salary Sheet, Final Disbursement, Employee Bank Details and Employee imports, and `short_bank` prints the same full name in reports. UBL and other banks are unchanged.

## Which bank record pays (27 Nov 2026)
- The bank sheets read the salary record (`employee_salaries.details`) first and Employee information > Bank Information only when it is blank.
- Saving the employee form now writes the Bank Information fields **that the save changes** (Bank, Account #, Account Title, Branch Code) to the salary record too (`org._sync_bank`), with an audit line naming the fields. Unchanged or emptied fields change nothing. So somebody with `write:employee` changes where a salary is paid.
- The Salary Advice Processing Entity filter is an exact match on the employee's Processing Entity: "Orion Studios" does not include "Orion" or a blank one.

## The profile bank decides (27 Nov 2026, replaces "salary record first" above)
- `employer_banks.paid_to`: Employee information > Bank Information comes first for bank, account, title and branch code; the salary record fills what the profile leaves blank. When the profile names another bank than the salary record, the record's account is not borrowed (the person is left out until the profile has the account). Used by the FT / IBFT sheets, the bank file, Salary Advice, the salary lists, the Payroll Summary and Salary Payout. The Salary Sheet import now updates the profile too.

## Which company account a line is paid from (27 Nov 2026, replaces rule 4's single sender)
- Each line's Company Account No and Sender Name are the employee's own company account (`employer_banks.for_employee`: Salary Setup's branch or account, else the Processing Entity's), only when it is a Bank Branch row. Otherwise Inoviotech's. So a sheet can hold more than one company account.

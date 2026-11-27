# Logic: employee separation

Read this when: you change exits, clearance, exit interviews, final settlement or rehire eligibility.
Skip it when: the change is a normal payslip.

## Where the code lives
- `backend/app/services/separation.py` (exit → clearance → interview → settlement → inactivation), `services/separation_policy.py` (glossary rules, `seed`), `services/payroll.py` (FnF payslip), `endpoints/separation.py`, requests `req:employee-exit`, `req:clearance`, `req:exit-interview` through `endpoints/requests.py`.
- Frontend: `src/components/separation/SeparationPages.tsx` (`FinalSettlementPage`, `ExitInterviewPage`), specs in `src/data/requests.ts` (`clearanceColumns`), Separation Settings in `ModuleSettings.tsx` (Clearance Template, Questionnaire Category, Exit Interview Template, General Setting).

## Rules
1. An exit request is filed by a login with `write:employee` (HR; `FILING_PERMISSION` in `endpoints/requests.py`, since 24 Nov 2026: an employee files a Resignation instead) and is approved on submission. With Clearance = Yes it creates one clearance request routed through the chosen Clearance Template; with Exit Interview = Yes an interview row. The exit row keeps the state of each step (`clearance`, `interview`, `settlement`).
2. The reason must belong to the exit type's category (voluntary = resignation, involuntary = termination). `GET /separation/policy` shows what it means before saving: rehire eligibility, cooling-off, notice deduction, rejoin date.
3. Voluntary: cooling-off 3 months when notice served or waived, 1 year and one salary deducted when not served; everybody rehire-eligible except "Blacklisted". Involuntary: severe reasons not eligible ("Permanently"); conduct/performance eligible after 1 year (Layoff, End of Contract: 3 months); NCNS, Anti-Nepotism, sleeping on the floor, prohibited items, moonlighting also cost one salary. "Personal Reason" and "Misconduct/Policy Breach- Other" need management approval.
4. Final Settlement = payslip type `FnF`: salary pro-rated to the leaving date over a 30-day month (`PAY_DAYS`: leaving on or after the last day of the pay cycle is 30/30, otherwise the days worked up to 30, so 16 March is 16/30; 10 Nov 2026), that month's additions and deductions, tax pro-rated, gratuity when the payroll setup has it (months of service x basic x percentage / 12; "Gratuity Calculation Method" Gross salary uses the gross instead of the basic). With the setup's "Do You Want To Include Pf Deduction Of FnF Month?" set to No (`fnfPF`) the provident fund lines (employee share and employer share) are left out of the settlement; Yes or not set keeps them. Approved per the Final Settlement chain (Auto Approved by default).
4a. Filing the exit (auto-approved) makes the employee Inactive at once (`inactivate_for_exit`); deleting the exit before its settlement makes them Active again (`reactivate_for_deleted_exit`). The login stays open until the FnF. Settlement screens find Inactive people with an open exit (`OrgFilter.exits`).
5. Approving the FnF (Auto Approved on save, or Payslip Approvals) makes the employee Inactive, stores the rejoin date in the profile and disables the login (never a super administrator) unless the exit says otherwise. Disbursement marks the exit `Done` and repeats the same inactivation (idempotent). "Blacklisted" sets the Blacklist flag. The Employee List Active column is `account_status`.
6. The Rehire upload and dialog refuse ineligible, blacklisted or still cooling-off people.
7. One exit at a time per employee (`separation.check_new_exit`): a new exit request is refused while the employee has one that is Pending or Approved and not yet settled (settlement not `Done`). Rejected, cancelled and deleted exits do not count.
8. HR (`delete:request`) can delete an exit until its final settlement has been run (`can_delete_exit`); the system's clearance and exit interview rows go with it (`linked_rows`). Once the FnF payslip exists the exit cannot be deleted; deleting that payslip while it is not approved puts the exit back to settlement `Not Run`, so it can be settled again.
9. Frozen while leaving: an employee with an open exit (Pending/Approved, settlement not Done) is left out of every employee list built on `OrgFilter` (Process Payroll Preview/Run, attendance, reports) unless `org.exits` is set; Final Settlement, Move To FnF = Yes and saved payslip lists set it, Since 2026-11-24 a list that asks for the inactive people (`OrgFilter.inactive`: a report with In-Active Employees = "inactive employees", the HR reports over the whole roster, an attendance screen with In-Active Employees = Yes) holds them too. The monthly payroll run never does (`payroll._run_list`).
10. Not built: Excel upload of settlements, notice-period shortfall and leave encashment in the settlement, the four Employee Separation reports.

## Sample
`GET /separation/policy?exit_type=Resignation&reason=New%20Job&notice_status=Not%20Served&leaving_date=2026-10-31` → cooling-off 1 year, rejoin 2027-10-31, notice deduction one salary, rehire eligible.

## Tests
`backend/tests/test_separation.py` (15), `test_separation_policy.py` (11), `test_rehire.py`.

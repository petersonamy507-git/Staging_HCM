# InovioHCM: project flow

This document turns the HR department's **HRMS Requirements Questionnaire** into the flow the system follows: what happens to an employee from the first letter to the last, which company rule is enforced where, who approves what, and what is still open. Keep it up to date when a rule changes.

## 1. Scope and phases

| Phase | Modules | State |
| --- | --- | --- |
| **1 (must-have)** | Employee data, Attendance, Leave, Payroll, Employee self-service | Built |
| **1 (top problems named by HR)** | Letters, Help Desk (employee issues and grievances), Data accuracy | Built |
| 2 | Requisition and recruitment, onboarding checklist, performance (KPI, 360, appraisal), training | Not started (menus show "not enabled") |
| Later / outside | Single sign-on, accounting posting, mobile app, document expiry tracking | See section 8 |

The customer is a group of eleven entities (Inoviotech, Zenium, Codex, Codified, JD Tech, Vanguard, Ink-Blaze, Apex, Orion, Synexio, Ivertex) with about 700 employees, planning for 500 more in three years. The entity name is the employee's **Employee Group** and prints on every letter.

## 2. The employee lifecycle

```mermaid
flowchart TD
    A[Offer: Offer Letter] --> B[Employee record created by HR<br/>CNIC, bank, emergency contact, photo]
    B --> C[Onboarding: assets issued, ID card photo, login created]
    C --> D[Probation: 3 months<br/>only sick leave, no loans]
    D -->|reminder 15 days before the end| E{Confirm or extend?}
    E -->|extend| D
    E -->|confirm: status changed by HR| F[Confirmation Letter drafted automatically<br/>HR reviews and issues]
    F --> G[Confirmed employee]
    G --> H[Daily work: attendance, leave, requests, payslips]
    H --> I[Changes: transfer, promotion, increment<br/>each with its letter]
    H --> J[Help Desk: questions, issues, grievances]
    H --> K[Resignation or termination]
    K --> L[Notice: 30 days<br/>one salary deducted if not served]
    L --> M[Clearance, exit interview, handover]
    M --> N[Final settlement: days worked, loans recovered]
    N --> O[Employee inactive, login closed<br/>Experience letter, rehire eligibility recorded]
    O -->|rehire eligible| B
```

## 3. Day-to-day flow

```mermaid
flowchart LR
    Device[ZKT biometric device] -->|device key or log upload| Punches
    Punches[Attendance days] --> Eval[Status per day<br/>30 min grace, late, early, absent]
    Req[Attendance / exemption requests] -->|approved| Punches
    Leave[Leave requests] -->|approved| Eval
    Eval --> Close[Attendance Close<br/>3 lates = 1 day, absence = 1 day]
    Close --> Payroll[Payroll run for the pay cycle<br/>26th to 25th]
    Allow[Allowances, bonuses, commission, loans, advances] --> Payroll
    Payroll --> Slip[Payslip: Pending]
    Slip -->|HR, Finance, CEO approve| Approved[Approved]
    Approved -->|disburse on the 10th| Paid[Employee notified, sees it online]
```

## 4. Approval flows

| Request | Route | Notes |
| --- | --- | --- |
| Leave | Line manager, then HR | HR may also decide out of turn (shown as "Forcefully Approved") |
| Attendance, exemption, work sheet, shift, shift transfer, other requests | Line manager | HR can always decide |
| Letter request (employment, bank, salary, visa) | HR | On approval the letter is issued and appears under My Letters |
| Payslips | One or more levels (HR, Finance, CEO) | Configure the levels in Payroll Settings > Employee Payslips; each level needs a different person |
| Loans and advances | Line manager, then payroll | Only confirmed staff; loans plus advances up to one gross salary; repaid within 5 months |
| Employee exit | Automatic, then clearance approvers | Final settlement waits for clearance |

A request with no saved route goes to the reporting line manager; if the employee has no manager it goes straight to HR. Rejecting needs a written reason, which the employee receives.

**HR Assistant (employee chat).** An employee may also ask the chat to file a leave request, a missing attendance request (Attendance Request) or an absence request (Exemption Request, Flag Type Absent) for themselves. It collects the missing details, checks them with the same rules as the form, shows a summary and files the request only after the employee confirms. The request then follows the same approval route as one made on the screen (line manager, then HR for leave). The chat never approves, never shows other people's data and never touches payroll.

## 5. Company rules and where they are enforced

| Rule (questionnaire) | Where |
| --- | --- |
| Employee types: Permanent, Probation, Part time, Contractual (A4) | Employee Status constant |
| 5 working days, about 15 shifts (A7, H3) | Attendance Settings > Shift Plan |
| 30 minutes grace for late arrival (H4) | General Attendance Setting > Attendance Rules (default 30) |
| 3 lates = 1 day deducted, absence = 1 day (H5) | Attendance Penalty Rule (seeded) and Attendance Close |
| No overtime (H6) | Salary Setup: overtime is off by default |
| Missed punch needs a request (H4) | Attendance Request |
| Biometric: ZKT (H1) | Organization > Biometric Device Settings: device key, punch push, log upload |
| Leave types and entitlements (I1) | Leave Settings > Leave Type (annual, casual, sick, maternity, paternity, Hajj, unpaid) |
| Lapse at year end, no encashment (I3) | Leave types: carry over and encashment off |
| Half day and short leave allowed (I5), no sandwich rule (I6) | Leave Type options |
| Documents for medical, Hajj, maternity leave (I7) | Leave Type: attachment from 1 day |
| Only sick leave on probation or notice (I8) | Leave request check |
| Pay cycle 26th to 25th (J1) | Payroll Setup > Pay Schedule > Month Start Day = 26 |
| Income tax by federal slabs (J6) | Payroll Setup > Tax slabs |
| Joined in the middle of the pay cycle: paid from the joining date only; joins after the cycle: no payslip that month (HR, 29 Oct 2026) | Payroll `calculate` takes the rest of the monthly salary off as "Pre Joining Date Deduction" (gross less the employed days at the per-day salary); `run` skips the person; Attendance Close does not count days before joining as absent |
| Commission and incentives variable, car/van fixed (J4, J8) | Commission and Bonus requests, Recurring Allowances |
| Loans: confirmed staff, up to one gross salary, 5 months (K3) | Loan and Advance Salary request checks |
| Reimbursements paid separately (K6) | Reimbursement requests are not in payroll unless marked |
| One month notice, one salary deducted if not served (O2, O5) | Final Settlement |
| Exit interview, exit form, handover (O3, O4, O7) | Exit Interview, Employee Clearance |
| Rehire eligibility recorded (O8) | The separation reason decides it (see section 5a); the Rehire upload refuses ineligible, blacklisted or still cooling-off people |
| Ghosting candidates blacklisted (D7) | Employee flag Blacklist |
| Letters: signed by Head of HR, printed copy, no register (G5-G8) | Letters module (reference number kept for audit) |
| Confirmation letter created automatically (G3) | When probation ends and the status is changed |
| Employees request employment, bank, salary, visa letters (G4) | Letters > Letter Request |
| Salary data for HR and Finance only (P5) | Roles `hr_admin`, `finance` |
| Notifications by email and in-app (P6) | Bell, plus optional SMTP email copies |
| Audit trail of changes (Q4) | Audit log and Employee History report |

**Leaving employees are frozen.** From the day an exit request is filed until its final settlement is Done, the employee appears only in Employee Separation and Final Settlement: not in the monthly Process Payroll Preview/Run, and not in attendance or report lists. A day with only one punch (in or out missing) counts as a day present in every summary, dashboard, report and paid-days figure, and is still listed under Missing. A salary change has an Effective Date: it takes effect from that month, and a saved payroll that is not yet disbursed is taken back so the run uses the new salary. Employee detail changes show in payroll through save and unsave, but never in a payslip that is already disbursed: they reach the next month's payslip. Download Sheet on a Process Payroll Preview gives the unsaved run as a workbook for a manual check. In that workbook every Car Allowance line (Car Allowance Standard, Difference, Arrears Standard, Arrears Difference, or an Allowance whose type is Car Allowance) is added into one Car Allowance column; the payslip itself keeps the lines apart.

## 5a. Separation reasons (the Separation Reasons Glossary)

Organization > Constant > Manage Resign Type holds the company's glossary, 26 voluntary and 44 involuntary reasons, and HR can edit it. Every exit and resignation request must use a reason of its category; the exit form shows what the reason means before it is saved.

| Exit | Reason decides | Rule |
| --- | --- | --- |
| Resignation (voluntary) | Cooling-off period | Notice served or waived off: 3 months. Notice not served: 1 year and one salary deducted in the final settlement. Everybody is eligible for rehire, except the reason "Blacklisted" |
| Termination (involuntary) | Rehire eligibility, cooling-off period, notice deduction | Severe reasons (theft, fraud, harassment, ...): not eligible, "Permanently". Conduct and performance reasons: eligible after 1 year (Layoff and End of Contract: 3 months). NCNS, Anti-Nepotism, sleeping on the floor, prohibited items and moonlighting also cost one salary |

* The server works out the rejoin date (leaving date plus the cooling-off period) and stores it with the exit. When the final settlement is approved, the employee is made Inactive (and the profile remembers the rejoin date); the Rehire upload then refuses the person until that date. Disbursement marks the exit done. "Blacklisted" also sets the Blacklist flag.
* "Personal Reason" and "Misconduct/Policy Breach- Other" need management approval (the form says so).
* An Employee Exit is filed by HR (a login that may edit employee records). An employee who wants to leave files a Resignation, which is approved by people; the exit itself is approved the moment HR files it (24 Nov 2026).
* An employee can have only one open exit. A second exit request is refused while the first is Pending or Approved and its final settlement is not done. HR can delete an exit that was filed by mistake until its settlement has been run (its clearance and exit interview go with it); a settlement that is not yet approved can be deleted and run again.
* The Employee Exit report shows the reason, rehire answer, cooling off, rejoin date and notice deduction.

## 5b. Employee records and changes (the HR flow document)

| Step | What the system does |
| --- | --- |
| New employee | The employee code is generated (the next number of the newest employee's series, or the prefix set in Employee Setting); a previous code can be kept. HR may set the login password on the Add Employee form (needs the official email). |
| Confirmation | When the status moves from Probation to confirmed, the confirmation letter is drafted and the leave entitlements are allotted, pro-rated from the month of confirmation to December. Nothing is allotted on probation. |
| Change CNIC or confirmation date | Employee > Employee Detail Change: a request that HR approves; the change is applied by the server and appears in the Employee History report. Transfers, promotions, demotions, line manager, department, entity, designation, cost center, salary and allowance have their own requests. |
| Rehire | Employee > Re-Hire Employee: search a former employee by code, CNIC, phone or name. The glossary rules (section 5a) decide whether they may return. They get a **new employee code**; the old record keeps its history and both records point to each other (Previous Employee Code, Rehired As / Rehired From). The Excel rehire upload works the same way. |
| Separation | Search the employee by name, code, CNIC or punch code, then the reason, voluntary or involuntary, attachment and comment (section 5a). |
| Positions and headcount | Organization > Positions and Headcount: approved headcount per designation (optionally per department, entity and station) against the people in it. |
| Upload payroll | Payroll > Upload Payroll: a Payroll Summary, Salary Sheet or Salary Change workbook, loaded as paid history or as pending payslips. |

## 5c. The ESS dashboard (the FlowHCM Dashboard document)

| Card | What it shows |
| --- | --- |
| User information | Name, code, designation, today's birthdays and work anniversaries, and MY INFO: the employee's details with the profile picture changed or cleared |
| Attendance summary | The month as a bar graph (hover for in/out, status and scheduled hours). Dropdowns: employee (managers see their team, HR everybody), month (current, previous, earlier) and graph (total worked hours or hours worked between the shift's start and end) |
| Mark attendance | Web sign-in and sign-out for those allowed to |
| Missing / Absent entries | Two tabs; each date links to the attendance request form with the date filled in |
| Leave balance, Requests and approvals | Leave left per type; every kind of request the employee made with how many were approved and pending |
| Attendance visualization | Daily worked hours, scheduled hours and the weekly average as lines, with each week's scheduled and worked hours below |
| Attendance summary (counts) | Present, absent, leave, half day leave, quarter day leave, off days, late, early, missing entries |
| Requests and approvals | Two tabs: My Requests (pending and approved counts for every request type) and My Approvals (what waits for the person's decision) |
| Team management, payslips, news, polls | Own manager and team; own payslips; announcements; polls the employee can vote on (a vote can be changed until the poll closes) |

**System** (Dashboard > System) is not an HR card. It shows this computer (CPU, memory, swap, disks, how long it has been on) and this website (calls, errors, how long they take, the slowest recent calls, and whether the database answers). The numbers are read when the page is open and are not saved. Only the system administrator and the hidden developer can open it.

When attendance has been loaded only up to an earlier day (for example the device feed stopped, or the history was imported), the dashboards show that last loaded day and say so; days after it show as No Data, not as absences. Hovering a bar shows the day's time in and out, break and remote hours and total worked hours. The payslip is a document (earnings beside deductions, net salary) that prints alone on one page. On the Attendance Dashboard Quick View, Overall Attendance, In/Out Activity and the department summary each keep their own day; Auto Reminders also cover expiring CNIC, passport, visa, health insurance and contract dates. Quarter day leave is supported next to half day and full day.

## 5d. Organization screens (QA pass)

- **Poll** (Organization > Poll): a poll has a title, start and end date, a question, two or more different options and an audience (employee status, country, province, city, area, station, department, group, designation, gender, exempted employees). Only the people the audience matches can vote and get the notification (an email too when *Send Email* is Yes). Polls can be edited, closed and deleted from the row menu.
- **Gazetted Holidays**: filter card (country ... religion, title, year, month, flag, holiday type) and a full Add/Edit form (title, date, type, special holiday, who it applies to, exempted employees, send email, description). The record keeps `[Holiday, Date, Stations, Status, {details}]`; attendance only reads the date and the stations, so a holiday with stations applies to those stations only. Exempted employees and Send Email are stored with the holiday but are not yet applied by attendance or the mailer.
- **Project and Task**: filter card as in the original (Status and Project Mode start on Active/Open), list with Employee Count, Details icon and Active tick, and a *Project Details* / *Task Details* page (station, department, customer, worksite, description and a table of employees with hourly rate or task role and lead). The team leader shown in the Task list is the line marked *Task Lead*.
- **Month Close and Day Close**: filter card plus a list of employees (code, name and their country, station, department, group, vendor). *Add* is a page of scope boxes (country ... employee) that creates one row for every active employee the boxes match, in one call (`POST /records/{screen}/bulk`). *Process Overtime* (Day Close) saves the chosen days, people and whether the hours are considered. These are records only: they do not yet lock payroll or attendance or change overtime pay.
- **Geo-Location Restriction**: every active employee with For Login / For Attendance switches, an IP address and a mobile id (kept under `org-employee-geo`), filters including *IP Address Mapped*, Export / Upload Excel (CSV or xlsx with EmployeeCode, ForLogin, ForAttendance, IPAddress, MobileId), *Apply Same Geo-Location* (copies the first ticked employee to the others) and *Save Geo-Location*. *Location Details* opens the list of places (latitude, longitude, radius, station), with add, edit and delete. The settings are not yet checked at sign-in or when attendance is marked.
- **Poll** list: filters (title, year, month, status, flag), *Repost* (runs an earlier poll again from today with no votes), Added On / Modified On, audience and details.
- **Organization Settings** has its own left menu, as in the original: System Configuration, Custom Fields, Company Settings, Biometric Device Settings, Document Management, Card Template and Email Domain Setting (they are no longer separate entries in the Organization sidebar; their addresses still work). *System Configuration* is a set of accordions (Attendance, Leave, Payroll, Employee, Dashboard, Employee Separation) of ON/OFF switches saved as soon as they are moved (`org-system-config`); they are stored but most do not yet change the behaviour of the module. *Custom Fields* has the filter card, list and add form; the fields are recorded but are not yet shown on the forms they name.
- **Organization Settings screens**: *Company Settings* (company name, account manager, employee limit, URL, dates and logo), *Biometric Device Settings* (token settings, a Manage Devices list and the device key / log upload), *Document Management* (which modules may carry attachments; storage shows 0 because the project does not store attachments yet), *Card Template* (templates with orientation and border, the fields on the card, front/back pictures and the style of each field; fields are placed in a fixed order, not dragged) and *Email Domain Setting* (the allowed domains; they are recorded but not yet checked against employee emails).
- **Reading a ZKTeco device**: in Biometric Device Settings > Manage Devices, each device (IP, port 4370, optional numeric password) has *Sync Now* in its row menu. The server connects to the device over TCP (the `pyzk` library), reads its punches and saves them like a log upload (first punch of a day = sign-in, last = sign-out; days corrected by hand are kept). Only private network addresses are allowed. The device's user id must equal the employee's Punch Code. Punches dated before 2015 or in the future (a device whose clock was never set) are ignored and counted. Sync is manual; there is no scheduled sync yet.
- **Attendance screens (QA pass)**: Attendance Request has *View Report* and *Add Irregular Attendance Request* (the same form, saved with Change Type "Irregular Attendance"); its Details icon opens the *Attendance Request Comparison* (the sign in/out the day had when the request was made, in red when there was none, beside the requested ones in green; requests made before this change show no previous data). Work Sheet takes several lines (project, dates, times, remarks, attachment name; attachments are not stored). Shift Request has *Add Multiple Shift Request*: look up employees and days (optionally only irregular ones), pick a desired shift and reason for each ticked row and submit them all. Swap and Transfer requests show *Employee Attendance Details For Shift* for both employees. Attendance Close lists have an *In-Active Employees* filter, Schedule has the full organisation filters (`GET /schedules` accepts them) and the Shift Plan settings tab has *View Report*. What "irregular" means is our reading: a day with a late/early flag or an unclear status.
- **Bank advice and final disbursement**: *Payroll > Process Salary Distribution* has a *Bank Advice (IBFT file)* panel: choose month, year, employee group and/or processing entity and a remarks label, preview who is paid and download the CSV in the UBL upload layout (Company Account No, Customer Unique ID `yyyymmdd-Payroll-001`, FT for UBL accounts and IBFT for other banks, whole-rupee net salary, UBL accounts as the 9-digit account number, bank codes UBL 86 and HBL 54 only). Left out, with the reason: salary on hold, no bank account, cheque / PSEB / cash payments. The company account is the Bank Branch whose name carries the company name. Uploading a *Payroll Summary (final disbursement)* workbook (the one with Processing Entity and Employee Bank columns) marks the payslips disbursed, keeps who paid and when on the payslip ("Paid by Orion on 13-Oct-2026"), puts a "(HOLD)" bank on hold and fills missing bank details of the employee's salary.
- **Attendance Summary report** (Reports > Attendance > Attendance Summary) now has the layout of the original Employee Attendance Summary: one row per employee for the whole period (up to 400 days) with 42 columns (days by kind, present / absent / missing / early / late / short / half-day counts, scheduled, worked, absent, short, excess and late time). Club and sandwich days and break time are shown as 0 (not tallied here; the Attendance Close screen has them). It can only be as true as the attendance loaded: the system holds September 2026 onwards, so a period that starts earlier shows days before that as absent or unscheduled. *Monthly Attendance Summary* keeps its monthly rows.
- **Payroll screens (QA pass)**: *Upload Payroll* is no longer in the Payroll menu (the import still works from the command line and the payroll upload API). Advance Salary, Overtime, Allowance, Deduction, PF Withdrawal, Hold Salary, Gratuity Withdrawal and Fund Management have *View Report*; Overtime has *Apply Multiple Overtime* (days with a sign in and out, overtime hours worked outside the shift, reason, remarks; one request per ticked day); Tax Adjustment and Reimbursement take several lines (the request keeps the total as its Amount and the first line's date/type/category for payroll); Opening Tax has only the Opening Tax category and type, and Tax Adjustment no longer offers it. Fund Management has the original filters, *Add VPS* and the fields Calculate From Salary Change Date, Employer Contribution Start After and Exit Type (these are recorded; the payroll run does not use them yet). Salary Changes has *Export Allowance Change Excel* (every recurring allowance with an empty NewAmount column) and shows the employee's current and updated salary beside the form. Salary Distribution takes a station (dropdown) and a percentage (number) per line. Payroll Setup > Pay Schedule has a Payslip Logo that is printed on that setup's payslips.
- Every list that has an Add button now has Edit and Delete in its row menu (Department too; a department that still has employees cannot be deleted). Action menus open above the table so they are never clipped.
- **Schedules named after their hours**: a Work Schedule workbook whose ScheduleName is a time range ("09:00 PM - 06:00 AM") is read as a shift. The importer matches it to the Shift Plan by start and end time (two minutes of tolerance, so "11:59 PM" meets "12:00 AM"), adds the shift when it is new, and gives that month a schedule of the same name (the shift on weekdays, OFF on Saturday and Sunday). Employees whose month is already planned day by day from an attendance report keep that plan while it works the sheet's shift; when it does not, the sheet's schedule replaces it, and the days the old plan set one by one are kept as shift overrides so the Attendance Detail sheet's Sch In/Out dates and Time In/Out stay exact. An *Inoviotech Schedules* workbook (Code, EmployeeName, Station, Department, Shifts such as "8pm to 5am") has no month, so it becomes the current month's schedule; rows like "wfh" or "-" have no hours and are skipped. Both import from the command line (`scripts/import_xlsx.py`), not from a screen.
- **Shift Plan timing mid-cycle**: changing a shift's start or end time (or the overnight flags) on Shift Plan applies the new times across the open pay cycle (26→25). Only days before that cycle's 26th stay on an Inactive snapshot (`{name} · until {cycle-start}`).
- **A shift change covers the whole 26-to-25 month** (from the November 2026 cycle): the attendance month runs from the 26th to the 25th. When an employee's schedule for a month is changed, even part-way through, the days from the 26th of the month before take the new shift on the same weekday. Late / Early / Absent / Missing and worked hours are recomputed on every screen, in Attendance Close and in the chart. The previous month's cycle (to the 25th) keeps the old shift. A shift set on one day (Amend Employee Shift, a shift request) still wins. Punches entered by hand are kept and only re-judged. A payslip already saved keeps its figures until Unsave and a new run. Cycles before 26 Oct 2026, already paid, are unchanged.
- **Late sign-out on the weekend after a night shift**: when someone on a night shift presses Check-Out on the following day off, up to 8 hours after the shift ended and without a Check-In on that day first, the punch is the night shift's sign-out. The day off stays a weekend; it does not become Missing Att On Holiday.
- **Thumb in and thumb out**: device punches are matched to the person's own shift, not to the calendar day. A shift owns the punches from 4 hours before it starts to 5 hours after it ends (never past the halfway point to the neighbouring shift), so 5, 7 or 10 hour shifts are judged by their own length. The first punch in that window is the thumb in, the last one the thumb out. On a night shift (09:00 PM to 06:00 AM) the morning punch is that shift's thumb out and is never the next day's thumb in. Days off and unscheduled days use the calendar day. The out date is the next day whenever the out time is earlier than the in time.
- **Check-Out only**: the sign-out of a device day is the last punch the device recorded as Check-Out. A day whose last punch is a Check-In has no sign-out and is Missing Attendance (it appears in the employee's Missing Entry list on the dashboard) until a Check-Out arrives or HR amends the day. Punches that came without a Check-In/Check-Out state (a text log) still use the first and the last punch.
- **Employee Role screens**: *Employee Role* has *Upload Role Excel* (columns EmployeeCode and RoleTemplate; sample download included; unknown employees or templates are skipped and reported). The *Role Templates* tab lists the 8 editable templates plus the ones created there; *Apply Role Templates* also offers the four fixed ones (System Administrator(Full Access), Subordinate Reporting to a Manager(Limited Access), Manager(Limited Access), HR Manager(Limited Access)). The Resignation form asks for a *Last Preferred Working Date* (required).
- **Role Templates and permissions** (Employee > Employee Role): a permission is `verb:part-of-the-system` (View, Add / Edit, Delete, Approve / Manage on Employee records, Personal and banking details, Departments, Employee requests, Letters, Attendance, Leave, Payroll, Organization setup, Company and system settings, Staffing reports, Announcements, Polls, Help Desk, Login accounts, Audit logs and Roles and permissions). The same permissions are what the API enforces and what the app is told at sign in. The built-in templates keep the permissions of the login role they stand for (SystemAdmin and System Administrator(Full Access) are everything and cannot be edited; HREntityCordinator, FirstlineHR and HR Manager(Limited Access) are HR; AccountsHead is Finance; Manager, User, ADMIN, ENTITYHEAD, Subordinate Reporting to a Manager and Manager(Limited Access) are an ordinary employee). Everyone can look: choosing a template or an employee shows the permission table. Somebody with *write:access* (a super administrator, or any template given it) can tick permissions for a template (a built-in one that was edited can be reset), create a template (optionally cloned) and delete one nobody uses, give one employee permissions of their own (shown as given or taken away against their template) and *Apply to the login* when an imported template never reached the login. Nobody can give more than they have themselves, and nobody can take roles and permissions away from themselves. A template that was never edited and a person with no permissions of their own behave exactly as before. Menus follow the permissions: a person with the HR-side permission of a part of the system (for example Add / Edit on Employee records) sees that menu.
- **Employee screens as in the original**: Employee Role keeps *Employee Role*, *Copy Role* and *Role Templates* in a menu on the left of the page. The Employee Info Request form is the full employee form with the Employee drop down as its first field; until somebody is chosen every field is greyed out. The form's steps (General, Additional, Company, Documents) are round icons with their name below.
- **Processing Entity**: the company that pays an employee (Inovio, Orion, Apex, PSEB) is a field of Employee information (Additional Information > Payroll Information), picked from *Organization > Constant > Processing Entity*. The Payroll Summary sheet has a *Processing Entity* column that reads it from the employee every time it is built, and the Bank Advice (IBFT file) filter uses it, so changing it on the employee changes it in the sheet. An entity that only came from an imported Final Disbursement workbook is kept as a fallback until the employee has one of their own, and importing that workbook fills it in for employees that have none.
- **PSEB payroll setups** (2026-10-30): each company that pays some people through PSEB has a second Payroll Setup named `PSEB <company>` (Zenium Ink, Inoviotech, Ink Blaze, Vanguard, JD Tech, Apex, Orion, Codified). Process Payroll can filter Move To FnF and Only Remaining Employees; Salary Setup can set Fixed Amount overtime per working day, holiday, gazetted and special.
- **Run list, saved list** (2026-11-02): Run Payroll lists the people who have no payslip for the month; Save moves them to the saved list (Apply shows only that list). A saved payslip is final: nothing approved later (loan adjustment, deduction, bonus) changes it, and reports read only saved payslips. Unsave puts the person back on the run list, recalculated.
- **Leavers in reports** (2026-11-24): somebody whose exit is filed but whose final settlement is not done stays out of the active employee lists and payroll, but a report or attendance screen asked for the inactive employees lists them with the other people who left. The monthly payroll run never includes them; Move To FnF does.
- **Deleting an employee** (2026-11-21): Delete in the Employee List action menu is for the system administrator and for HR with All Entities (the Delete permission on Employee records, and no entity limit). The employee disappears from every list, report and payroll and their login stops working; nothing is erased, and the employee code and email can be used for a new record. InActive keeps the person in the lists; Delete is for a record that should not be there. Nobody deletes their own record or somebody with more access than themselves.
- **Exit makes the employee Inactive** (2026-11-07): the moment an Employee Exit is filed the employee becomes Inactive (earlier status kept; deleting the exit before the settlement restores it). Final Settlement still lists them; the login closes at the settlement.
- **Loans in payroll** (2026-11-07): every loan with a balance left comes off the payslip automatically, one instalment a month and never more than the balance: approved Loan requests from their repayment start date, and loans carried over from the previous system from their last Loan Installment and Loan Balance. A cleared loan is not deducted.
- **Unsave and the payroll lock** (2026-10-30): after Save, HR can Unsave the whole payroll or only some people (not yet disbursed), edit and save again. This is open until the 8th of the month after the pay cycle ends (setting Payroll Lock Day, default 8). HR can Unsave at any time, also after that. After the lock day the payroll is closed for Run, Save, deleting a payslip and Tax Adjustments for that month need the permission "Closed payroll", which only the system administrator has and can give. Later changes never reach a closed payroll.
- **Employee list QA (2026-10-26)**: codes are numbers, names have no digits, mobile numbers are digits, the CNIC is written `00000-0000000-0` automatically, the date of birth and CNIC dates come from the calendar, an employee must be 18 or older, State is a province dropdown, the list shows who added and changed a record and lists the newest first, Send Credentials can email the setup links (when SMTP is set) or download them, and the session is renewed while the app is open. Employee Transfer has *Apply for Employee Transition* (promotion, demotion or correction with a new employee code, punch code and designation).
- **Employee salary, shift and devices (2026-10-26)**: the employee form's salary is the Salary Setup that Process Payroll reads; Process Payroll for one company lists only that company's people without a salary; Employee Code is editable but unique; after creating an employee the system asks which shift schedule they join this month; the ten biometric devices of the group are listed with their public addresses and are read in parallel every 5 minutes (a device that cannot be reached from the server is skipped).
- **Employee Matrix**: compact filter card, "Not Set" for missing designation/department, exits counted from leaving dates (96 former employees have no leaving date and are noted on the chart).

- **System Logs** (Organization > System Logs, `read:audit`): every sign-in, failed sign-in and sign-out is recorded with time, IP address and screen size, and so is everything a person changes or opens (employee record, report, dashboard); User Last Login shows each login's latest sign-in. Lines are never edited.

- **Notifications follow Entity Rights.** An employee sees only their own notifications. An HR login limited to some entities is told only about the employees of those entities (requests waiting for HR, help desk issues, confirmation letters) and its announcements reach only those entities; HR with All Entities hears about everybody. An approver named in a route is always told.
- **Entity Rights** (Employee > Employee Role): each manager's login is given the entities (Employee Groups, e.g. JD Tech, Ink Blaze) it can see and work with in full, or All Entities. A limited login sees only those employees and everything of theirs (attendance, leave, payroll, requests, reports, dashboards) and cannot add an employee to, or move one into, another entity. The Role Template says what may be done, the entity says for whom. Built-in template **Complete but no Organization Edit rights**: sees everything, works the people side, cannot edit the Organization menu, logins or roles.

## 6. Roles and access

| Role | Can do |
| --- | --- |
| `super_admin` | Everything, user management |
| `hr_admin` (HR manager, Head of HR) | All HR screens, approvals, letters, help desk queue, data quality, payroll |
| `finance` | Salary data, payroll reports and dashboard, payslip approval and disbursement |
| `employee` | Own profile requests, attendance, leave, payslips, letters, help desk; approves for their reports when named in a route |
| `developer` | Read-only technical access |

The menu only shows what the signed-in role may open; the API refuses everything else.

**Role Templates** (Employee > Employee Role) are labels on the employee record. They give a login more access only when a **super administrator** assigns them: SystemAdmin and "System Administrator(Full Access)" make the login `super_admin`; HREntityCordinator, FirstlineHR and "HR Managers(Limited Access)" make it `hr_admin`; AccountsHead makes it `finance`; everything else is `employee`. An HR login assigning a template changes the label only, never the access.

## 7. Employee data accuracy

* Saving an employee checks the CNIC (13 digits, not used by anyone else) and the mobile number.
* **Employee > Data Quality** lists missing, malformed and duplicated data (CNIC, mobile, date of birth, bank account, email, punch code, reports-to, probation overdue) with a link to open each record and an export.
* Employees ask HR to change their details through Employee Info Request; HR approves.
* Uploads follow the supplied Excel templates exactly; rows that cannot be used are listed instead of being dropped silently.

## 8. Open points

Answers the questionnaire left blank, or decisions HR still has to make:

* A2 departments and cost centers, B3 requisition approval chain, C4 interview stages, K2 benefit limits by grade, Q6 retention policy, R2 accounting system, R3 mail and calendar platform.
* **Single sign-on** with company email (R4): sign-in uses the company email and a password today; Google or Microsoft sign-in needs the identity provider details.
* **Accounting posting** (J14): payslips are not posted to an external ledger.
* **Leave entitlements** for maternity (90), paternity (7) and Hajj (14) days are placeholders until HR confirms them.
* **Payslip approval levels**: set the three levels (HR, Finance, CEO) in Payroll Settings; create the Finance and CEO logins.
* Night-shift punches are assigned to the calendar day of the punch.
* Recruitment, performance, training and a mobile app belong to later phases.

## 9. Operating notes

* **Email**: set `SMTP_HOST` (and the other `SMTP_*` values) in `backend/.env`; without it only the in-app bell is used.
* **Biometric**: open Organization > Biometric Device Settings, copy the device key, and send punches with the `X-Device-Key` header, or upload the device log.
* **Templates**: edit letter wording in Letters > Letter Templates; upload templates for every bulk screen are downloadable from the screen itself.
* **First-time data checks**: run Employee > Data Quality, fix the high-severity items first (CNIC, bank account, duplicates).

## 7b. Two-factor sign-in (2026-11-05)
Every login except the User role (by default; `TWO_FACTOR_SCOPE=admins` limits it to the full-access, HR admin and finance roles) must use an authenticator app (TOTP) at sign-in. Decision: TOTP with a QR code, not an e-mail code, because no mail server is set up and a code from an app works offline; recovery codes cover a lost phone; the hidden developer login is not forced (it may turn it on). Setting `TWO_FACTOR_ENFORCE=false` lifts the requirement without touching logins that turned it on.

- **Paid days, deduction sheets, uploads** (2026-11-10): a month is always 30 paid days; a joiner gets the days employed (at most 30); the final settlement of a leaver is pro-rated over 30. In the Employee Deduction Excel a Count is a number of days: with Amount 0 the deduction is Count x one day's pay. An uploaded sheet is approved at once (the uploader needs the approve right); HR can approve the Allowance it filed for somebody else; HR and the system administrator can delete requests (also Approved ones, also several ticked rows at once) while the employee's payroll for that month is not saved.
- **Which payroll blocks a request** (2026-11-10): a request with a date (deduction, allowance, bonus ...) belongs to the payslip whose pay cycle holds that date (26th to 25th here: 27 Sep is in October's payslip). Only when that payslip is saved can the request no longer be filed, changed or deleted.
- **HR filings** (2026-11-10): a Salary Change, an Allowance or a Deduction added by HR, and every row of an Upload Excel, is approved at once, except for a request about the HR login's own pay. HR and the system administrator can cancel or delete a payroll request (approved ones too) until the payroll of its month is saved; a waiting, rejected or cancelled request can always be deleted.

- **Security rules of 24 Nov 2026** (`18-security-review.md`, third pass): an Employee Profile or Info request can never set a password, a Role Template with access, the account status or the User Name, and the approver sees a summary the server wrote; an Employee Exit is filed by HR; one payroll request moves at most 100,000,000; Sign Out ends the login's sessions on every device; five wrong passwords lock the machine that typed them out of that login for 15 minutes, not the login for everybody; the device key is shown once and kept as a hash.

**Payslip tax line (26 Nov 2026).** A payslip prints income tax once: a deduction titled Income Tax, Tax or Tax Deduction is part of the Income Tax line, and no empty "Income Tax 0" prints beside another tax that has an amount, for every entity.

**Bulk approval and filters (27 Nov 2026).** An approver can approve the ticked or all pending requests from a request list, and all Pending payslips of the applied filters in Payslip Approvals. Organisation filters accept several values; any one of them matches.

**Bank details (27 Nov 2026).** A bank detail changed on the employee form is the one salaries are paid to: it is written to the salary record as well.

**Which bank (27 Nov 2026).** The bank on the employee's profile decides whether the salary is on the FT sheet (UBL) or the IBFT sheet (another bank).

**Paying account (27 Nov 2026).** Each salary on the bank sheets is paid from the employee's own company account (e.g. The Orion Studios); Inoviotech's account when none is set.

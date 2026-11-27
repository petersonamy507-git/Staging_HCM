# 17 - Routes

**Read this when:** you need the address of a screen or an API call, or want to see every route at once. Generated from the code on 27 Oct 2026 (the frontend menus in `src/data/screens.ts`, the backend from the FastAPI app). The per-module meaning of the endpoints is in [05-api.md](05-api.md) and [06-logics/README.md](06-logics/README.md).

## 1. Frontend pages

The router (`src/App.tsx`) has these patterns; everything else is a menu entry below. A page the signed-in person may not open shows *Access Denied*.

| Address | Page |
| --- | --- |
| `/` | ESS Dashboard (the first dashboard tab) |
| `/dashboard/:tab` | Dashboards: `attendance`, `payroll`, `recruitment`, `matrix` (`360` redirects here), `helpdesk`, `organogram`, `trend`, `system` (full access and the developer only); HR and Finance only except `ess` and `organogram` |
| `/reports` | Redirects to the first report (`/reports/attendancedetail`, `/reports/salarysheet` for Finance) |
| `/reports/:section` | One report form and result (HR and Finance only); the ids are in section 1.2 |
| `/:module` | A module's first screen |
| `/:module/:section` | A screen of a module (section 1.1) |
| `/setup-password?token=...` | Password setup from a Send Credentials link (signed-out) |
| sign in | Shown instead of any address while nobody is signed in |

### 1.1 Module screens (`/<module>/<id>`)

**organization** (20)

| Address | Screen |
| --- | --- |
| `/organization/system-logs` | System Logs |
| `/organization/database` | Database (developer login only; nobody else is offered it) |
| `/organization/department` | Department |
| `/organization/announcement` | Announcement |
| `/organization/Poll` | Poll |
| `/organization/gazettedHolidays` | Gazetted Holidays |
| `/organization/ipRestriction` | Geo-Location Restriction |
| `/organization/project` | Project |
| `/organization/Task` | Task |
| `/organization/MonthClose` | Month Close |
| `/organization/dayClose` | Day Close |
| `/organization/constant` | Constant |
| `/organization/OrganizationSetting` | Organization Settings |
| `/organization/customFields` | Custom Fields |
| `/organization/companySettings` | Company Settings |
| `/organization/positions` | Positions and Headcount |
| `/organization/biometricDeviceSettings` | Biometric Device Settings |
| `/organization/documentManagement` | Document Management |
| `/organization/IdCardTemplate` | Card Template |
| `/organization/emailDomainSetting` | Email Domain Setting |
| `/organization/emailSettings` | Email Settings |

**employee** (17)

| Address | Screen |
| --- | --- |
| `/employee/list` | Employee List |
| `/employee/EmployeeProfileRequest` | Employee Profile Request |
| `/employee/employeeTransfer` | Employee Transfer |
| `/employee/EmployeeRole` | Employee Role |
| `/employee/EmployeeInfoRequest` | Employee Info Request |
| `/employee/employeeChange` | Employee Detail Change |
| `/employee/EmployeeResignation` | Employee Resignation |
| `/employee/AdditionalInfoRequest` | Additional Info Request |
| `/employee/Suggestions` | Suggestions |
| `/employee/EmployeeApproval` | Employee Approvals |
| `/employee/DataQuality` | Data Quality |
| `/employee/AmmendEmployeeDepartment` | Amend Employee Department |
| `/employee/EmployeeInfoApprovalSettings` | Employee Info Approval Settings |
| `/employee/EmployeeFieldMandatorySettings` | Employee Field Mandatory Settings |
| `/employee/SuggestionCategory` | Suggestion Category |
| `/employee/EmployeeSetting` | General Employee Setting |
| `/employee/AdditionalInfoSettings` | Additional Info Settings |

**separation** (6)

| Address | Screen |
| --- | --- |
| `/separation/EmployeeExit` | Employee Exit |
| `/separation/FinalSettlement` | Final Settlement |
| `/separation/ClearanceApproval` | Employee Clearance |
| `/separation/ExitInterview` | Exit Interview |
| `/separation/EmpSeparationApprovals` | E Separation Approvals |
| `/separation/EmployeeSeprationSettings` | E. Separation Settings |

**attendance** (12)

| Address | Screen |
| --- | --- |
| `/attendance/request` | Attendance Request |
| `/attendance/ExemptionRequest` | Exemption Request |
| `/attendance/worksheet` | Work Sheet |
| `/attendance/ShiftRequest` | Shift Request |
| `/attendance/attendanceClose` | Attendance Close |
| `/attendance/ammendAttendance` | Amend Attendance |
| `/attendance/ammendEmployeeShift` | Amend Employee Shift |
| `/attendance/timeSheetApproval` | Attendance Approvals |
| `/attendance/shiftTransferApproval` | Shift Transfer Approval |
| `/attendance/schedule` | Schedule |
| `/attendance/ShiftTransferRequest` | Shift Transfer Request |
| `/attendance/AttendanceSettings` | Attendance Settings |

**leave** (4)

| Address | Screen |
| --- | --- |
| `/leave/request` | Leave Request |
| `/leave/CompensationLeave` | Compensation Request |
| `/leave/leaveApproval` | Leave Approvals |
| `/leave/LeaveSettings` | Leave Settings |

**payroll** (24)

| Address | Screen |
| --- | --- |
| `/payroll/setup` | Payroll Setup |
| `/payroll/SalarySetup` | Salary Setup |
| `/payroll/generatePayroll` | Process Payroll |
| `/payroll/PayrollApprovals` | Payroll Approvals |
| `/payroll/PayslipApprovals` | Payslip Approvals |
| `/payroll/AdvanceSalary` | Advance Salary Request |
| `/payroll/leaveEncashment` | Leave Encashment Request |
| `/payroll/OvertimeRequest` | Overtime Request |
| `/payroll/Allowance` | Allowance Request |
| `/payroll/taxAdjustment` | Tax Adjustment Request |
| `/payroll/Deduction` | Deduction Request |
| `/payroll/Bonus` | Bonus Request |
| `/payroll/Reimbursement` | Reimbursement Request |
| `/payroll/processSalaryDistribution` | Process Salary Distribution |
| `/payroll/Commission` | Commission Request |
| `/payroll/loanRequest` | Loan Request |
| `/payroll/loanAdjustment` | Loan Adjustment Request |
| `/payroll/ProfitFund` | Profit Fund |
| `/payroll/FundManagement` | Fund Management |
| `/payroll/salaryChanges` | Salary Changes Request |
| `/payroll/pfWithdrawal` | PF Withdrawal Request |
| `/payroll/HoldSalary` | Hold Salary Request |
| `/payroll/gratuitywithdrawal` | Gratuity Withdrawal |
| `/payroll/PayrollSettings` | Payroll Settings |

**letters** (6)

| Address | Screen |
| --- | --- |
| `/letters/my` | My Letters |
| `/letters/LetterRequest` | Letter Request |
| `/letters/issue` | Issue Letter |
| `/letters/register` | Letters Register |
| `/letters/approval` | Letter Approvals |
| `/letters/templates` | Letter Templates |

**helpdesk** (3)

| Address | Screen |
| --- | --- |
| `/helpdesk/raise` | Raise an Issue |
| `/helpdesk/mine` | My Issues |
| `/helpdesk/all` | All Issues |

**recruitment** (1)

| Address | Screen |
| --- | --- |
| `/recruitment/off` | Recruitment |

**others** (1)

| Address | Screen |
| --- | --- |
| `/others/off` | Others |

### 1.2 Reports (`/reports/<id>`)

**HR Reports** (20)

| Address | Report |
| --- | --- |
| `/reports/departmentheadercount` | Department Header Count |
| `/reports/employeeacademics` | Employee Academics Report |
| `/reports/EmployeeAssetReport` | Employee Asset Report |
| `/reports/employeeCard` | Employee Card |
| `/reports/employeedepartment` | Employee Department |
| `/reports/employeedependantreport` | Employee Dependant |
| `/reports/employeedocument` | Employee Document |
| `/reports/employeehistory` | Employee History |
| `/reports/employeelistreport` | Employee List |
| `/reports/employeelocation` | Employee Location |
| `/reports/employeematrices` | Employee Matrix |
| `/reports/employeeprofile` | Employee Profile |
| `/reports/employeeStatistics` | Employee Statistics |
| `/reports/employeeutilization` | Employee Utilization |
| `/reports/resignationdetail` | Resignation Detail |
| `/reports/employeerolereport` | Employee Role Report |
| `/reports/resignationsummary` | Resignation Summary |
| `/reports/employeetrasnferreport` | Employee Transfer |
| `/reports/pollreport` | Poll Report |
| `/reports/suggestion` | Suggestion Report |

**Attendance Reports** (33)

| Address | Report |
| --- | --- |
| `/reports/attendanceActivityLogs` | Attendance Activity Logs |
| `/reports/attendanceAnalysisReport` | Attendance Analysis |
| `/reports/absentemployees` | Absent Employees |
| `/reports/attendancedetail` | Attendance Detail |
| `/reports/attendancedetailswift` | Attendance Detail Swift |
| `/reports/attendanceRegister` | Attendance Register |
| `/reports/attendanceRegisterDetail` | Attendance Register Detail |
| `/reports/attendanceRequest` | Attendance Request |
| `/reports/attendancesummary` | Attendance Summary |
| `/reports/attendanceTurnoverreport` | Attendance Turnover |
| `/reports/breakDetails` | Break Details |
| `/reports/breakLogs` | Break Logs |
| `/reports/consecutiveDaysReport` | Consecutive Days Report |
| `/reports/earlycomers` | Early Comers |
| `/reports/earlyleavers` | Early Leavers |
| `/reports/shiftreport` | Employee Shift Report |
| `/reports/shiftPlanReport` | Shift Plan Detail Report (opened from Attendance Settings > Shift Plan) |
| `/reports/exemptionRequest` | Exemption Request |
| `/reports/irregularShiftReport` | Irregular Shift Report |
| `/reports/latecomers` | Late Comers |
| `/reports/locationDetail` | Location Detail |
| `/reports/locationWiseActivityReport` | Location Wise Activity Report |
| `/reports/manualreport` | Manual Entry Report |
| `/reports/manualLogReport` | Manual Logs |
| `/reports/machineLogReport` | Machine Logs |
| `/reports/physicalattendencereport` | Physical Attendance Report |
| `/reports/CompanyMissingAtt` | Missing Attendance |
| `/reports/monthlyattendancesummary` | Monthly Attendance Summary |
| `/reports/offdayreport` | Recent Off Day Request Report |
| `/reports/SandwichDeductionReport` | Sandwich Deduction Report |
| `/reports/shifthistoryreport` | Shift History Report |
| `/reports/workschedule` | Work Schedule |
| `/reports/worksheetdetail` | WorkSheet Detail |
| `/reports/worksheetsummary` | WorkSheet Summary |

**Leave Reports** (6)

| Address | Report |
| --- | --- |
| `/reports/leaveSummary` | Employee Leave Summary |
| `/reports/leaveBalance` | Leave Balance |
| `/reports/leaveLedger` | Leave Ledger |
| `/reports/leaveQuota` | Leave Quota |
| `/reports/leaveRequest` | Leave Request |
| `/reports/leaveTrend` | Leave Trend (Graphical) |

**Payroll Reports** (48)

| Address | Report |
| --- | --- |
| `/reports/advancesalaryreport` | Advance Salary Report |
| `/reports/allowancereport` | Allowance Report |
| `/reports/bonusreport` | Bonus Report |
| `/reports/dailywagesbyattendance` | Daily Wages (Attendance) |
| `/reports/dailywagessummary` | Daily Wages Summary |
| `/reports/deduction` | Deduction Report |
| `/reports/eobiReport` | EOBI Report |
| `/reports/employeewisefbrtaxreport` | Employee Wise FBR Tax Report |
| `/reports/gratuityBalance` | Gratuity Balance Report |
| `/reports/graduityledger` | Gratuity Ledger Report |
| `/reports/IncrementDecrementReport` | Increment/Decrement Report |
| `/reports/LeaveEncashmentreport` | Leave Encashment Report |
| `/reports/loanreport` | Loan Balance Report |
| `/reports/LoanLedgerReport` | Loan Ledger Report |
| `/reports/loanSchedule` | Loan Report |
| `/reports/manualovertimeanalysis` | Manual Overtime Analysis |
| `/reports/netPayables` | Net Payables |
| `/reports/OvertimeDetailReport` | Overtime Detail Report |
| `/reports/overtimepayoutreport` | Overtime Payout Report |
| `/reports/manualovertimereport` | Overtime Register Report |
| `/reports/overtimereport` | Overtime Summary |
| `/reports/OverTimeRequestForAllEmployeesReport` | Overtime Request Report |
| `/reports/payslip` | Payslips |
| `/reports/payrollanalysis` | Payroll Analysis |
| `/reports/payrollcomparison` | Payroll Comparison |
| `/reports/PayrollComparisonCostCenterWiseReport` | Payroll Comparison Cost Center Wise |
| `/reports/payrollsummary` | Payroll Summary |
| `/reports/penaltyreport` | Penalty Report |
| `/reports/pfledger` | PF Ledger Report |
| `/reports/providentfundsreport` | Provident Fund Report |
| `/reports/reimbursement` | Reimbursement Report |
| `/reports/salaryAdvice` | Salary Advice |
| `/reports/chequePrint` | Salary Advice Cheque Print |
| `/reports/salaryDistributionReport` | Salary Distribution Report |
| `/reports/salaryhistoryreport` | Salary History Report |
| `/reports/salarypayoutreport` | Salary Payout |
| `/reports/salaryreport` | Salary Report |
| `/reports/salarychange` | Salary Change Report |
| `/reports/salarysheet` | Salary Sheet |
| `/reports/socialsecurityreport` | Social Security Report |
| `/reports/shortTimededReport` | Short/Excess Time Adjustment Report |
| `/reports/taxcertificate` | Tax Certificate |
| `/reports/taxreconciliationreport` | Tax Reconciliation Report |
| `/reports/taxliabilityreport` | Tax Liability Report |
| `/reports/VoluntaryPensionSchemeReport` | Voluntary Pension Scheme Report |
| `/reports/YearlyTaxComputation` | Yearly Tax Computation |
| `/reports/yearlytaxreport` | Yearly Tax Report |
| `/reports/MonthlyTaxReport` | Monthly Tax Report |

**E.Separation Reports** (4)

| Address | Report |
| --- | --- |
| `/reports/employeeClearance` | Employee Exit Report |
| `/reports/ExitInterviewReport` | Exit Interview Report |
| `/reports/clearanceReport` | Clearance Report |
| `/reports/finalSettlement` | Final Settlement Report |

## 2. API routes (185), all under `/api/v1`

Permission is `verb:resource` data (CLAUDE.md rule 2). *any login* means every signed-in user; empty means the route checks the person inside (their own records) or is public (`/auth/login`, `/health`).

### access (10)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/access/catalog` | - | Catalog |
| GET | `/access/templates` | - | Templates |
| POST | `/access/templates` | - | Create Template |
| PUT | `/access/templates/{name}` | - | Set Template Permissions |
| DELETE | `/access/templates/{name}` | - | Delete Template |
| GET | `/access/employees/{employee_id}` | - | Employee Access |
| PUT | `/access/employees/{employee_id}` | - | Set Employee Access |
| POST | `/access/employees/{employee_id}/apply` | - | Apply To Login |
| GET | `/access/entities` | - | Entity Options |
| PUT | `/access/employees/{employee_id}/entities` | - | Set Employee Entities |

### announcements (4)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/announcements` | read:announcement | List Announcements |
| POST | `/announcements` | write:announcement | Create Announcement |
| PUT | `/announcements/{announcement_id}` | write:announcement | Update Announcement |
| DELETE | `/announcements/{announcement_id}` | delete:announcement | Delete Announcement |

### attendance (16)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/attendance/days` | - | List Days |
| PUT | `/attendance/days` | - | Save Days |
| POST | `/attendance/register` | - | Upload Register |
| POST | `/attendance/repost` | - | Repost |
| GET | `/attendance/reposts` | - | Repost History |
| GET | `/attendance/shifts` | - | List Shift Days |
| PUT | `/attendance/shifts` | - | Save Shift Days |
| POST | `/attendance/shift-upload` | - | Upload Shifts |
| GET | `/attendance/close` | - | Close Grid |
| POST | `/attendance/device-punches` | - | Device Punches |
| POST | `/attendance/device-punches/upload` | - | Upload Device Log |
| POST | `/attendance/devices/sync` | - | Sync Device |
| POST | `/attendance/devices/status` | - | Device Status |
| POST | `/attendance/devices/set-time` | - | Set Device Time |
| GET | `/attendance/device-key` | write:setting | Get Device Key |
| POST | `/attendance/device-key/rotate` | write:setting | Rotate Device Key |
| GET | `/attendance/shift-of` | any login | Shift Of |

### attendance-requests (3)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/attendance-requests` | read:attendance | List Attendance |
| POST | `/attendance-requests` | write:attendance | Create Attendance |
| PATCH | `/attendance-requests/{request_id}/decision` | approve:attendance | Decide Attendance |

### audit-logs (1)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/audit-logs` | read:audit | List Audit |

### auth (6)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| POST | `/auth/login` | - | Login |
| POST | `/auth/logout` | any login | Logout |
| POST | `/auth/refresh` | any login | Refresh |
| GET | `/auth/me` | any login | Me |
| POST | `/auth/change-password` | any login | Change Password |
| POST | `/auth/setup-password` | - | Setup Password |

### chat (5)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/chat/session` | any login | Get Session |
| DELETE | `/chat/session` | any login | New Chat |
| POST | `/chat/messages` | any login | Send Message |
| POST | `/chat/confirm` | any login | Confirm Action |
| POST | `/chat/cancel` | any login | Cancel Action |

### dashboard (10)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/dashboard/system` | full access or developer | System performance (live; 404 for everyone else) |
| GET | `/dashboard/options` | read:employee | Filter Options |
| GET | `/dashboard/attendance` | - | Attendance |
| GET | `/dashboard/attendance/entries` | - | Attendance Entries |
| GET | `/dashboard/payroll/{card}` | read:payroll | Payroll Card |
| GET | `/dashboard/matrix` | - | Matrix |
| GET | `/dashboard/organogram` | read:employee | Organogram |
| GET | `/dashboard/ess` | any login | Ess |
| PUT | `/dashboard/ess/photo` | any login | Ess Photo |
| POST | `/dashboard/ess/mark` | write:attendance | Ess Mark |

### data-quality (2)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/data-quality/summary` | any login | Summary |
| GET | `/data-quality/issues` | approve:employee | Issues |

### departments (4)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/departments` | read:department | List Departments |
| POST | `/departments` | write:department | Create Department |
| PUT | `/departments/{department_id}` | write:department | Update Department |
| DELETE | `/departments/{department_id}` | delete:department | Delete Department |

### employees (14)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/employees` | read:employee | List Employees |
| POST | `/employees` | write:employee | Create Employee |
| GET | `/employees/export` | read:sensitive | Export Employees |
| POST | `/employees/import` | write:employee | Import Employees |
| POST | `/employees/import/{kind}` | write:employee | Import Employee Kind |
| GET | `/employees/next-code` | read:employee | Next Employee Code |
| GET | `/employees/former` | read:sensitive | Former Employees |
| POST | `/employees/{employee_id}/rehire` | write:employee | Rehire Employee |
| GET | `/employees/{employee_id}` | read:employee | Get Employee |
| PUT | `/employees/{employee_id}` | write:employee | Update Employee |
| DELETE | `/employees/{employee_id}` | delete:employee | Delete Employee |
| PATCH | `/employees/{employee_id}/flags` | write:employee | Set Employee Flags |
| POST | `/employees/password-links` | write:employee | Create Password Links |
| POST | `/employees/password-links/email` | write:employee | Email Password Links |

### health (1)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/health` | - | Health |

### helpdesk (7)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/helpdesk/options` | any login | Options |
| POST | `/helpdesk/tickets` | any login | Raise Ticket |
| GET | `/helpdesk/tickets` | any login | List Tickets |
| GET | `/helpdesk/summary` | any login | Summary |
| GET | `/helpdesk/tickets/{ticket_id}` | any login | Get Ticket |
| PATCH | `/helpdesk/tickets/{ticket_id}` | any login | Update Ticket |
| POST | `/helpdesk/tickets/{ticket_id}/comments` | any login | Comment |

### leave (2)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/leave/days` | read:leave | Leave Days |
| GET | `/leave/summary` | read:leave | Leave Summary |

### leave-balances (2)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/leave-balances` | read:staffing | List Leave Balances |
| GET | `/leave-balances/options` | read:staffing | Leave Balance Options |

### leave-quotas (2)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/leave-quotas` | read:staffing | List Leave Quotas |
| GET | `/leave-quotas/options` | read:staffing | Leave Quota Options |

### leave-requests (3)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/leave-requests` | read:leave | List Leave |
| POST | `/leave-requests` | write:leave | Create Leave |
| PATCH | `/leave-requests/{request_id}/decision` | approve:leave | Decide Leave |

### letters (8)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/letters/kinds` | any login | Kinds |
| POST | `/letters/preview` | - | Preview |
| POST | `/letters` | - | Create Letter |
| GET | `/letters` | any login | List Letters |
| GET | `/letters/{letter_id}` | any login | Get Letter |
| PUT | `/letters/{letter_id}` | - | Edit Letter |
| POST | `/letters/{letter_id}/issue` | - | Issue Letter |
| POST | `/letters/{letter_id}/cancel` | - | Cancel Letter |

### mail (4)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/mail/settings` | read:setting | Get Mail Settings |
| PUT | `/mail/settings` | write:setting | Save Mail Settings |
| GET | `/mail/status` | any login | Mail Status |
| POST | `/mail/test` | write:setting | Send Test Email |

### notifications (4)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/notifications` | any login | Inbox |
| POST | `/notifications/read-all` | any login | Read All |
| POST | `/notifications/{notification_id}/read` | any login | Read One |
| DELETE | `/notifications/{notification_id}` | any login | Remove |

### payroll (19)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/payroll/upload/template` | - | Upload Template |
| POST | `/payroll/upload` | - | Upload Payroll |
| GET | `/payroll/salaries/{employee_id}` | - | Get Salary |
| PUT | `/payroll/salaries/{employee_id}` | - | Save Salary |
| POST | `/payroll/run` | - | Run Payroll |
| POST | `/payroll/preview` | - | Preview Payroll |
| POST | `/payroll/preview/sheet` | write:payroll | Preview Sheet |
| POST | `/payroll/payslips/reverse-disbursement` | approve:payroll | Reverse Disbursement |
| GET | `/payroll/disbursements` | read:payroll | Disbursement Ledger |
| GET | `/payroll/payslips/{payslip_id}/disbursements` | read:payroll | Payslip Disbursements |
| POST | `/payroll/save` | - | Save Payroll |
| GET | `/payroll/payslips` | - | List Payslips |
| GET | `/payroll/payslips/sheet` | read:payroll | Payslip Sheet File |
| GET | `/payroll/payslips/{payslip_id}` | any login | Get Payslip |
| GET | `/payroll/payslips/{payslip_id}/document` | any login (own approved payslip, or read:payroll) | Get Payslip Document |
| DELETE | `/payroll/payslips/{payslip_id}` | - | Delete Payslip |
| POST | `/payroll/payslips/decision` | - | Decide Payslips |
| POST | `/payroll/payslips/disburse` | - | Disburse |
| POST | `/payroll/unsave` | - | Unsave Payroll |
| GET | `/payroll/my-payslips` | any login | My Payslips |
| GET | `/payroll/balances/{employee_id}` | - | Balances |
| POST | `/payroll/distribution/preview` | - | Distribution Preview |
| GET | `/payroll/bank-advice` | - | Bank Advice Preview |
| GET | `/payroll/bank-advice/file` | - | Bank Advice File |
| GET | `/payroll/allowance-change-export` | - | Allowance Change Export |

### polls (6)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/polls` | read:poll | List Polls |
| POST | `/polls` | write:poll | Create Poll |
| PUT | `/polls/{poll_id}` | write:poll | Update Poll |
| DELETE | `/polls/{poll_id}` | delete:poll | Delete Poll |
| POST | `/polls/{poll_id}/vote` | read:poll | Vote In Poll |
| PATCH | `/polls/{poll_id}/status` | write:poll | Set Poll Status |

### positions (4)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/positions` | read:department | List Positions |
| POST | `/positions` | write:department | Create Position |
| PUT | `/positions/{position_id}` | write:department | Update Position |
| DELETE | `/positions/{position_id}` | delete:department | Delete Position |

### records (5)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/records/{screen}` | any login | List Records |
| POST | `/records/{screen}` | write:record | Create Record |
| POST | `/records/{screen}/bulk` | write:record | Create Records |
| PUT | `/records/{screen}/{record_id}` | write:record | Update Record |
| DELETE | `/records/{screen}/{record_id}` | delete:record | Delete Record |

### reports (2)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/reports/{report_id}` | any login | Generate |
| GET | `/reports/{report_id}/xlsx` | any login | Download Xlsx |
| GET | `/reports/{report_id}/csv` | any login | Download Csv |

### requests (4)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/requests/{screen}` | read:request | List Requests |
| POST | `/requests/{screen}` | write:request | Create Request |
| PATCH | `/requests/{screen}/{request_id}/decision` | read:request | Decide Request |
| DELETE | `/requests/{screen}/{request_id}` | delete:request | Delete Request |
| PATCH | `/requests/{screen}/{request_id}/flag` | read:request | Flag Request |

### schedules (13)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/schedules` | - | List Schedules |
| POST | `/schedules` | - | Create Schedule |
| PUT | `/schedules/{schedule_id}` | - | Update Schedule |
| DELETE | `/schedules/{schedule_id}` | - | Delete Schedule |
| GET | `/schedules/{schedule_id}/employees` | - | Schedule Employees |
| PUT | `/schedules/{schedule_id}/employees` | - | Assign Employees |
| POST | `/schedules/copy` | - | Copy Month |
| GET | `/schedules/roster` | - | Schedule Roster |
| POST | `/schedules/roster` | - | Set Roster Shift |
| POST | `/schedules/roster/unschedule` | - | Unschedule From Roster |
| GET | `/schedules/unscheduled` | - | Unscheduled |
| GET | `/schedules/unscheduled/file` | - | Unscheduled File |
| POST | `/schedules/upload` | - | Upload Unscheduled |

### separation (5)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/separation/policy` | read:request | Policy |
| POST | `/separation/final-settlement/preview` | - | Preview |
| POST | `/separation/final-settlement/save` | - | Save |
| PUT | `/separation/interviews/{interview_id}` | approve:request | Complete Interview |
| GET | `/separation/ready-count` | - | Ready Count |

### settings (2)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/settings/{screen}` | read:setting | Get Settings Values |
| PUT | `/settings/{screen}` | write:setting | Save Settings Values |

### gateway (2)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/g/key` | public | Gateway Key |
| POST | `/g` | the inner call's own | Gateway |

### developer (6)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/developer/openapi` | developer login only | Api Description |
| GET | `/developer/tables` | developer login only | Tables |
| GET | `/developer/tables/{name}` | developer login only | Rows |
| POST | `/developer/tables/{name}/rows` | developer login only | Add Row |
| PUT | `/developer/tables/{name}/rows` | developer login only | Change Row |
| POST | `/developer/tables/{name}/rows/delete` | developer login only | Delete Row |

### system-logs (3)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/system-logs/data` | read:audit | Data Logs |
| GET | `/system-logs/last-logins` | read:audit | Last Logins |
| GET | `/system-logs/options` | read:audit | Log Options |

### uploads (3)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/uploads/templates` | any login | List Templates |
| GET | `/uploads/templates/{key}` | any login | Download Template |
| POST | `/uploads/parse` | any login | Parse Upload |

### users (4)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/users` | read:user | List Users |
| POST | `/users` | write:user | Create User |
| POST | `/users/{user_id}/reset-password` | write:user | Reset User Password |
| PATCH | `/users/{user_id}` | write:user | Update User |

### work-schedules (2)

| Method | Path | Permission | What |
| --- | --- | --- | --- |
| GET | `/work-schedules` | read:staffing | List Work Schedules |
| GET | `/work-schedules/options` | read:staffing | Work Schedule Options |

# 01. Project information

Read this when: you need to know what InovioHCM is for, who uses it and what "done" means.
Skip it when: you already know the product and only need code details (go to [03-architecture.md](03-architecture.md)).

## One-liner

InovioHCM is the in-house HR system of the Inoviotech group. It replaces the hosted FlowHCM "Basecamp" product, screen for screen, and loads the group's history from FlowHCM's Excel exports.

## The customer

- A group of eleven entities: Inoviotech, Zenium, Codex, Codified, JD Tech, Vanguard, Ink-Blaze, Apex, Orion, Synexio, Ivertex. (Source: the HRMS Requirements Questionnaire, read in an earlier chat and kept in my notes.)
- About 703 employees at the time of the questionnaire, 500 more expected in three years. The database today holds about 1,120 employee records including former staff; 723 had a September 2026 schedule.
- Salaries are paid by four processing entities: Inovio, Orion, Apex, PSEB.
- Employee groups (the entity an employee belongs to) include Synexio Technologies, JD Tech, Ivertex Labs, Inoviotech Pvt Ltd. Stations include NTP INV, NTP APX, NTP VG, NTP ORN, NTP IB, NTP IVT, ALP JD, ALP INV.
- Two ZKTeco biometric devices: 10.100.3.20 (MB360) and 10.100.1.5 (Head Office), both on port 4370.
- Banks: UBL (code 86, own-bank FT transfers) and HBL (code 54, IBFT). Company account 285645785 at UBL, sender name INOVIOTECH PRIVATE LIMITED.

## Target users

| User | What they do in the system |
| --- | --- |
| HR team (Head of HR decides) | Everything: employee records, attendance, leave, payroll, letters, help desk, reports, roles |
| Finance (`finance` login role) | Payslip approval and disbursement, payroll reports, bank advice |
| Line managers | Approve their reports' requests when named in an approval chain |
| Every employee (ESS) | Own dashboard, sign in/out on the web, requests (attendance, leave, letters, payroll), payslips, help desk |
| System administrator (`super_admin`) | Logins, role templates and permissions |

## Goals

1. Full parity with the FlowHCM screens the HR team uses today (Organization, Employee, Attendance, Leave, Payroll, Reports, Separation, Letters, Help Desk).
2. All historical data loaded from the FlowHCM exports so reports match the old system (payslips, attendance detail, schedules, leave quotas and balances, disbursements).
3. The top three problems named by HR solved: automated letters, employee issues and grievances (Help Desk), employee data accuracy (Data Quality).
4. Live biometric attendance from the ZKTeco devices.

## Non-goals (for now)

- Recruitment, performance (KPI, 360, appraisal), training: phase 2, menus show "not enabled".
- Single sign-on with the company email, accounting posting, mobile app, document expiry tracking: later or outside scope.
- Reproducing FlowHCM's report page layouts (ID cards, signature footers); reports are plain tables with print and CSV.
- Storing uploaded attachments (only file names are kept).

## Success criteria

- Every FlowHCM screen from the screenshots and QA lists exists and behaves the same. The QA rounds in this chat were driven by screenshot batches; each was fixed and verified in the browser.
- Imported figures agree with the old system: September 2026 payslip nets all match the Final Disbursement workbook; the Attendance Detail workbook agrees with the engine on 99.7% of days; the IBFT file reproduces the reference file for the same group.
- Backend test suite green (217 tests at the last full run on 2026-10-24) and `tsc --noEmit` clean.
- [ASSUMED] Go-live "asap" per the questionnaire; no date was given in this chat.
- [UNKNOWN: acceptance sign-off by the Head of HR, production hosting target] see [12-status.md](12-status.md) and [14-roadmap.md](14-roadmap.md).

## Where the detailed rules are

- Business rules and the employee lifecycle: [PROJECT_FLOW.md](PROJECT_FLOW.md) (kept up to date during the build).
- Module logic: [06-logics/](06-logics/).
- Reference material: `docs/FlowHCM-Manual/` (eight .docx manuals and screenshots), `docs/screen-specs/index.html`, `src/data/workScreens.json` and `src/data/reportDefs.json` (screen and report transcriptions).

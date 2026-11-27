# Logic: frontend shell, routing and theme

Read this when: you add a screen, change the menus, the logo, the theme or global behaviour.
Skip it when: the change is inside one existing screen.

## Where the code lives
`src/main.tsx`, `src/App.tsx`, `src/state/AppProvider.tsx`, `src/components/layout/AppShell.tsx`, `ModuleFrame.tsx`, `SideNav.tsx`, `Logo.tsx`, `src/components/pages/CatalogPage.tsx`, `src/data/screens.ts`, `src/data/catalog.ts`, `src/lib/access.ts`, `src/lib/api.ts`, `src/style.css`, `src/components/ui/SelectSearch.tsx`.

## Rules
1. Routes: `/` ESS dashboard; `/dashboard/:tab`; `/reports/:section`; `/:module` redirects to the first section the account may open; `/:module/:section` → `CatalogPage`; `/setup-password?token=` works signed out.
2. `src/data/screens.ts` holds the menu as a tab-separated table (`Module<TAB>Label<TAB>/path`); `screenId(path)` with `ID_ALIAS`; ids in `EMPLOYEE_CUSTOM`, `ATTENDANCE_CUSTOM`, `LEAVE_CUSTOM` (and all Payroll and Separation rows) render custom components; others render `SettingsForm` or `MasterList` from `workScreens.json`.
3. `CatalogPage` is the dispatcher: `if (module === ... && item.id === ...)` chains map ids to components; request ids use `specFor(id)` → `RequestPage`; Organization Settings ids are wrapped in `OrganizationSettingsFrame`.
4. Menus hide what `canOpen` refuses; the server is the real guard.
5. `AppProvider` holds the session, every employee, generic lists, settings, notifications and dialog state; `api()` adds the Bearer token and handles 401 (`inoviohcm:unauthorized`).
6. **Theme**: navy `#0f3a7c` and teal `#14a698` tokens (`--navy`, `--teal`, `--accent`), Poppins for the logo; cards white on a light background; sticky table headers with z-index 4/5/6 and `.card-body.scroll { padding-top: 0 }` so headers never overlap titles.
7. **Logo**: `<Logo />` = navy gradient tile with three people and a teal tick, then "Inov<i with red dot>o" in navy, "HCM" in teal and ".ai" in an orange-to-red gradient. Real text, so it scales (`.logo { font-size: 27px }`, 34px on the sign-in card, 20px on small screens).
8. **Sidebar** (`.sidenav`): sticky, `max-height: calc(100vh - 108px)`, `overflow-y: auto` (a later `overflow: hidden` rule once broke scrolling; keep it auto).
9. **Tabs**: horizontal tab style everywhere (`.inner-nav.log-tabs:not(.vertical)`), vertical only for System Logs and the Employee Role left menu (`.vertical`).
10. **Selects**: `SelectSearch` turns every native `<select>` into a searchable overlay; option `data-search` adds extra search text.
11. **Dialogs**: `Modal` with focus trap; confirm/prompt via `app.confirm` / `app.promptText`; toasts via `app.notify(text, tone)`.
12. **Printing**: payslips and letters open in their own window with inline CSS.

## Tests
None automated; verified in the browser each round. `npx tsc --noEmit` must pass.
- Loading state (`lib/api.ts`, `components/ui/LoadingBar.tsx`, `SelectSearch.tsx`): every API request (except the notification poll and the token renewal) counts in `pendingRequests()`; `trackLoading(promise)` counts any other piece of loading, such as the employee list that is read in several pages. While the count is above zero a thin bar runs across the top of the page (after 250 ms, so quick answers do not flash it) and an open drop-down with nothing to show says `Loading…` instead of `No match`. An open drop-down follows its options as they arrive (a MutationObserver on the select), so a list that fills after it was opened updates by itself.
- Look (27 Oct 2026): colours live in the `:root` tokens at the top of `src/style.css` (`--blue`, `--navy`, `--teal`, `--bg`, `--line`, `--text`, `--ok`, `--bad`) and the tokens of the theme layer at the end (`--surface-subtle`, `--blue-soft`, `--radius-card`, `--radius-control`, `--radius-badge`, `--ring`, `--fade`). The theme layer only sets colours, radii, shadows, focus rings and transitions, so a later rule that sets a size or position must not go into it. Chart colours are written in `components/dashboard/Charts.tsx` (`PALETTE`, grid and label colours), `EssDashboard.tsx` (`STATUS_COLOR`, series) and `MatrixDashboard.tsx`.

## On/Off switches (26 Nov 2026)
- On the report forms and Card Template only the switch itself toggles; the label text and the space beside it do nothing (`.switch-knob` in `ReportsPage.tsx`).

## Multi-select filters (27 Nov 2026)
- The organisation filters take several values: attendance, payroll and separation screens (`OrgFilters`), Reports (filters with `org`), the request lists and Approvals pages (`isMulti` in `RequestPage.tsx`), Employee Approvals, and the Employee Group of Run Payroll and Bank Advice. `MultiFilter` (in `ui/MultiSelect.tsx`) sends "Karachi|Lahore"; nothing or everything picked is --ALL--. `OrgFilter` (`endpoints/attendance.py`, `picked`) matches any of them. Add / Edit forms stay single.

- Also multi-select (27 Nov 2026): report filters Payroll Setup, Processing Entity, Employee's Bank, Designation and Gender (`SEVERAL` in `ReportsPage.tsx`, `Ctx.chosen` in the report engine), Bank Advice's Processing Entity, and the Employee List filters (`FieldConfig.type = 'multi'`). One choice by nature, left single: month, year, format, payslip type / period, pay schedule, payment method, Employer's Bank, Branch, Yes/No filters. Other list screens' filters are not converted.

## Filter boxes reset after Apply (27 Nov 2026)
- After Apply (Generate Report on reports) the boxes go back to their standard values; the list or result keeps what was applied. In `OrgFilters`, a button beside Apply (Preview, Show Approved) still gets the applied values while the boxes are untouched; the Repost form (`hideClear`) keeps what was typed. Employee List uses `FilterForm resetAfterApply`. Not changed: System Logs (its paging reads the boxes).

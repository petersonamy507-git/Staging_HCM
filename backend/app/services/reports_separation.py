"""Reports: separation and leave (providers added after the first report engine in reports.py; each registers with @report and replaces an earlier provider of the same id).

Separation reports (Employee Exit, Exit Interview, Clearance, Final Settlement) look at every employee that matches the organisation filters, active or not:
an exit ends with the employee becoming Inactive, so the engine's default (active employees only) would hide exactly the people these reports are about.
Employee Exit is built from exit requests (`req:employee-exit`); for inactive employees that have no exit request it falls back to the leaving date and reason on
the employee record, and says so. Exit Interview, Clearance and Final Settlement come only from their own rows (`req:exit-interview`, `req:clearance`, FnF payslips):
nothing is derived for them.

Leave Request and Leave Trend read `req:leave-request` (the imported leave is stored there too, one row per leave) and the monthly Leave Balance import.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.models import Employee, LeaveBalance, ListRecord, Payslip
from app.services import leave as leave_service
from app.services import payroll as engine
from app.services.separation_policy import add_months
from app.services.reports import MONTHS, Ctx, ReportError, Result, _ym, dept, fmt, num, numbered, profile, records, report

# Report ids in this module that need the payroll permission (salary data).
PAYROLL_IDS: set[str] = {"finalSettlement"}

REQUEST_STATUSES = {"Pending", "Approved", "Rejected", "Cancelled", "Forcefully Approved", "Completed"}
ORG_KEYS = ("country", "province", "city", "area", "vendor", "station", "department", "sub_department", "employee_group", "employee", "code", "name", "division", "grade")
TREND_ORDER = ["Sick Leave", "Casual Leave", "Annual Leave"]
EVALUATIONS = ["Excellent", "Good", "Satisfactory", "Poor"]


# ---- shared helpers -------------------------------------------------------------------------------------------------


def request_status(ctx: Ctx) -> str:
    """The Status filter of the request reports. It has its own key (`request_status`) because `status` is also the Employee Status organisation filter;
    an old-style `status=Approved` is still understood."""
    wanted = ctx.get("request_status")
    if wanted:
        return wanted
    legacy = ctx.get("status")
    return legacy if legacy in REQUEST_STATUSES else ""


def scope(ctx: Ctx, everyone: bool = False) -> list[Employee]:
    """The employees matching the organisation filters. `everyone` adds the inactive ones (the people who left); the "In-Active Employees" list then narrows the inactive ones to those named.

    A request Status sent as `status` (it collides with the Employee Status filter) is not an employment status: the list is rebuilt without it."""
    sent = ctx.p.get("status", "").strip()
    employment = "" if sent in REQUEST_STATUSES else sent
    named = ctx.p.get("inactive_employees", "")
    if not everyone and employment == sent:
        return ctx.employees
    from app.api.v1.endpoints.attendance import OrgFilter  # imported late: the endpoint module imports the report engine

    org = OrgFilter(**{key: ctx.p.get(key, "") for key in ORG_KEYS}, status=employment, inactive_employees=named, inactive=everyone)
    org.exits = True  # these reports are about the people in Employee Separation, which OrgFilter otherwise leaves out of every list
    people = org.employees(ctx.db)
    if everyone and named:
        keep = {item.strip() for item in named.split(",") if item.strip()}
        people = [e for e in people if e.account_status == "Active" or e.name in keep]
    return people


def window(ctx: Ctx) -> tuple[date, date] | None:
    """The From/To Month and Year of the separation forms as a date range; None when the form sent none (then every date is listed)."""
    if ctx.p.get("from_month") and ctx.p.get("from_year"):
        return ctx.period()
    return None


def shown(value: Any) -> str:
    """A stored day as dd-Mon-yyyy; blank as --."""
    text = str(value or "").strip()
    day = leave_service.parse_day(text)
    return fmt(day) if day else (text or "--")


def data_of(row: ListRecord) -> dict[str, Any]:
    return row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}


def request_list(ctx: Ctx, screen: str, people: dict[str, Employee], span: tuple[date, date] | None, status: str = "") -> list[tuple[ListRecord, dict[str, Any], dict[str, Any], Employee]]:
    """Rows of `req:<screen>` of the given employees whose leaving date is inside the range (a row without a leaving date is kept)."""
    out = []
    for row in ctx.db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{screen}", ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        data = data_of(row)
        employee = people.get(str(data.get("employeeId")))
        if employee is None or (status and row.status != status):
            continue
        values = data.get("values") or {}
        left = leave_service.parse_day(str(values.get("LeavingDate") or ""))
        if span and left and not span[0] <= left <= span[1]:
            continue
        out.append((row, data, values, employee))
    return out


def served(first: date | None, last: date | None) -> str:
    """Years, months and days between two dates ("2y 3m 4d")."""
    if not first or not last or last < first:
        return "--"
    months = (last.year - first.year) * 12 + last.month - first.month - (1 if last.day < first.day else 0)
    return f"{months // 12}y {months % 12}m {(last - add_months(first, months)).days}d"


# ---- Employee Exit --------------------------------------------------------------------------------------------------


def route_text(data: dict[str, Any]) -> str:
    """The approvers of a clearance with what each decided ("Name (Approved) > Name (Pending)")."""
    decided = {str(item.get("by")): str(item.get("status")) for item in data.get("approvals") or [] if isinstance(item, dict)}
    return " > ".join(f"{step.get('name')} ({decided.get(str(step.get('name')), 'Pending')})" for step in data.get("route") or [] if isinstance(step, dict)) or "--"


@report("employeeClearance")
def employee_exit(ctx: Ctx) -> Result:
    """Employee Exit: one line per exit request; inactive employees with a leaving date and no exit request are listed from their employee record."""
    people_list = scope(ctx, everyone=True)
    people = {str(e.id): e for e in people_list}
    span, status = window(ctx), request_status(ctx)
    checklist = ctx.on("show_employees_clearance_check_list")
    clearances: dict[str, str] = {}
    if checklist:
        for row in ctx.db.scalars(select(ListRecord).where(ListRecord.screen == "req:clearance", ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
            clearances[str((data_of(row).get("values") or {}).get("ExitId"))] = route_text(data_of(row))
    lines: list[tuple[date, str, list[str]]] = []
    exited: set[int] = set()
    for row, data, v, e in request_list(ctx, "employee-exit", people, span, status):
        exited.add(e.id)
        policy = data.get("policy") or {}
        reason = str(v.get("ResignReason") or v.get("TerminationReason") or "")
        after = str(policy.get("rehireAfter") or ("Never" if policy.get("rehire") == "No" else ""))
        left = leave_service.parse_day(str(v.get("LeavingDate") or ""))
        lines.append((left or date.max, e.name, [
            e.code, e.name, e.station, dept(e), e.designation, shown(e.joining_date), str(v.get("ExitType") or "--"), reason or "--", shown(v.get("ResignationDate") or profile(e, "ResignDate")), shown(v.get("LeavingDate")),
            str(v.get("Reason") or "--"), str(policy.get("rehire") or v.get("RehireEligible") or "--"), str(policy.get("cooling") or "--"), shown(after) if after != "Never" else after or "--",
            "Yes" if policy.get("noticeDeduction") else "No" if policy else "--", str(data.get("clearance") or "--"), str(data.get("interview") or "--"), str(data.get("settlement") or "--"),
            f"Exit request ({row.status})", *([clearances.get(str(row.id), "--")] if checklist else []),
        ]))
    derived = 0
    if not status:
        for e in people_list:
            if e.account_status == "Active" or e.id in exited:
                continue
            leaving = profile(e, "LeavingDate")
            left = leave_service.parse_day(leaving)
            if span and (left is None or not span[0] <= left <= span[1]):
                continue
            remembered = (e.profile or {}).get("_rehire") or {}
            after = str(remembered.get("after") or "")
            derived += 1
            lines.append((left or date.max, e.name, [
                e.code, e.name, e.station, dept(e), e.designation, shown(e.joining_date), "--", profile(e, "LeavingReason") or profile(e, "ResignReason") or "--", shown(profile(e, "ResignDate")), shown(leaving), "--",
                str(remembered.get("eligible") or "--"), "--", shown(after) if after else "--", "--", "--", "--", "--", "Employee record (Inactive)", *(["--"] if checklist else []),
            ]))
    lines.sort(key=lambda item: (item[0], item[1]))
    columns = ["S#", "Employee Code", "Employee Name", "Station", "Department", "Designation", "Joining Date", "Exit Type", "Separation Reason", "Resign Date", "Leaving Date", "Reason", "Eligible for Rehire", "Cooling Off",
               "Can Rejoin From", "Notice Deduction", "Clearance", "Exit Interview", "Settlement", "Source", *(["Clearance Check List"] if checklist else [])]
    notes = []
    if derived:
        notes.append(f"{derived} of these exits come from the employee record (inactive employee with a leaving date and reason), not from an exit request: Exit Type, rehire eligibility, clearance, interview and settlement are not stored for them.")
    if not status:
        unknown = sum(1 for e in people_list if e.account_status != "Active" and e.id not in exited and not leave_service.parse_day(profile(e, "LeavingDate")))
        if unknown and span:
            notes.append(f"{unknown} inactive employees have no leaving date and are not listed in a date range.")
    if not lines:
        notes.append("No exit is recorded for this selection.")
    subtitle = f"From {fmt(span[0])} To {fmt(span[1])}" if span else ""
    return Result("Employee Exit", columns, numbered([line[2] for line in lines]), subtitle=subtitle, note=" ".join(notes))


# ---- Exit Interview and Clearance -----------------------------------------------------------------------------------


def nothing_stored(ctx: Ctx, screen: str, what: str, source: str) -> str:
    """The note of an empty report: records of that kind exist elsewhere in the selection, or the application holds none."""
    total = ctx.db.scalar(select(ListRecord.id).where(ListRecord.screen == f"req:{screen}", ListRecord.is_deleted.is_(False)).limit(1))
    if total:
        return f"No {what} matches this selection."
    return f"No {what} is stored in this application yet: the history of {source} needs an export from FlowHCM."


@report("ExitInterviewReport")
def exit_interviews(ctx: Ctx) -> Result:
    """Exit Interview Report: the interviews raised by exit requests (completed ones carry the template, date, evaluation and interviewer)."""
    people = {str(e.id): e for e in scope(ctx, everyone=True)}
    wanted, rows = ctx.get("evaluation_status"), []
    for row, data, v, e in request_list(ctx, "exit-interview", people, window(ctx)):
        evaluation = str(data.get("evaluation") or "")
        if wanted and evaluation != wanted:
            continue
        rows.append([e.code, e.name, dept(e), str(v.get("ExitType") or "--"), shown(v.get("LeavingDate")), str(data.get("template") or "--"), shown(data.get("interviewDate")), evaluation or "--", str(data.get("interviewedBy") or "--"),
                     str(data.get("remarks") or "--"), row.status])
    span = window(ctx)
    return Result("Exit Interview Report", ["S#", "Employee Code", "Employee Name", "Department", "Exit Type", "Leaving Date", "Template", "Interview Date", "Evaluation", "Interviewed By", "Remarks", "Status"], numbered(rows),
                  subtitle=f"From {fmt(span[0])} To {fmt(span[1])}" if span else "", note="" if rows else nothing_stored(ctx, "exit-interview", "exit interview", "past exit interviews"))


@report("clearanceReport")
def clearance(ctx: Ctx) -> Result:
    """Clearance Report: the clearance request of each exit, its template, approvers and status."""
    people = {str(e.id): e for e in scope(ctx, everyone=True)}
    rows = []
    for row, data, v, e in request_list(ctx, "clearance", people, window(ctx), request_status(ctx)):
        rows.append([e.code, e.name, dept(e), str(v.get("ExitType") or "--"), shown(v.get("LeavingDate")), str(data.get("template") or "--"), route_text(data), row.status])
    span = window(ctx)
    return Result("Clearance Report", ["S#", "Employee Code", "Employee Name", "Department", "Exit Type", "Leaving Date", "Clearance Template", "Approvers", "Status"], numbered(rows),
                  subtitle=f"From {fmt(span[0])} To {fmt(span[1])}" if span else "", note="" if rows else nothing_stored(ctx, "clearance", "clearance request", "past clearances"))


# ---- Final Settlement -----------------------------------------------------------------------------------------------


@report("finalSettlement")
def final_settlement(ctx: Ctx) -> Result:
    """Final Settlement Report: the FnF payslips (pro-rated salary to the leaving date plus additions less deductions and tax) of the chosen month; the ticked extras add the optional columns."""
    people = {e.id: e for e in scope(ctx, everyone=True)}
    month, year = ctx.get("month"), ctx.get("year")
    months: set[tuple[int, int]] | None = None
    if year:
        months = {_ym(year, month)} if month else {(int(year), m) for m in range(1, 13)}
    setup, period = ctx.chosen("payroll_setup"), ctx.get("payslip_period")
    exits = {row.id: data_of(row) for row in ctx.db.scalars(select(ListRecord).where(ListRecord.screen == "req:employee-exit", ListRecord.is_deleted.is_(False)))}
    ever = ctx.db.scalar(select(Payslip.id).where(Payslip.payslip_type == "FnF").limit(1))
    slips = [s for s in ctx.db.scalars(select(Payslip).where(Payslip.payslip_type == "FnF", Payslip.employee_id.in_(list(people) or [0])).order_by(Payslip.year, Payslip.month, Payslip.id))
             if s.status != "Rejected" and (months is None or (s.year, s.month) in months) and (not setup or s.payroll_setup in setup) and (not period or s.payslip_period in ("", period))]
    optional = ["CNIC No:", "Group", "Employment Status", "Gross Salary", "Joining Date", "Confirmation Date", "Leaving Date", "FnF start date", "FnF End Date", "FnF Days", "Resign Date", "Total Period of Service", "Grade", "Employee Exit Type"]

    def figures(slip: Payslip, e: Employee) -> dict[str, str]:
        lines = slip.lines or {}
        leaving = leave_service.parse_day(str(lines.get("leavingDate") or "")) or leave_service.parse_day(profile(e, "LeavingDate"))
        worked, _, total = str(lines.get("proRata") or "").partition("/")
        days = int(worked) if worked.isdigit() else None
        began = leaving - timedelta(days=days - 1) if leaving and days else None
        exit_data = exits.get(int(lines["exitId"])) if str(lines.get("exitId") or "").isdigit() else None
        return {
            "CNIC No:": e.cnic or "--", "Group": e.employee_group or "--", "Employment Status": e.employment_status or "--", "Gross Salary": num(slip.gross), "Joining Date": shown(e.joining_date),
            "Confirmation Date": shown(profile(e, "ConfirmationDate")), "Leaving Date": fmt(leaving), "FnF start date": fmt(began), "FnF End Date": fmt(leaving), "FnF Days": str(days) if days else "--",
            "Resign Date": shown(((exit_data or {}).get("values") or {}).get("ResignationDate") or profile(e, "ResignDate")), "Total Period of Service": served(leave_service.parse_day(e.joining_date), leaving),
            "Grade": e.grade or "--", "Employee Exit Type": str(((exit_data or {}).get("values") or {}).get("ExitType") or "--"),
        }

    chosen = [name for name in optional if name in ctx.extras]
    rows, totals = [], [Decimal(0)] * 4
    for slip in slips:
        e = people[slip.employee_id]
        shown_figures = figures(slip, e)
        rows.append([e.code, e.name, e.designation, dept(e), *[shown_figures[name] for name in chosen], num(slip.additions), num(slip.deductions), num(slip.tax), num(slip.net), slip.status])
        for i, value in enumerate((slip.additions, slip.deductions, slip.tax, slip.net)):
            totals[i] += engine.money(value)
    table = numbered(rows)
    if rows:
        table.append(["", "Total", "", "", "", *[""] * len(chosen), *[num(t) for t in totals], ""])
    note = ""
    if not rows:
        note = "No final settlement (FnF) payslip matches this selection." if ever else "No final settlement has been run in this application yet: the history of past FnF settlements needs an export from FlowHCM."
    return Result("Final Settlement Report", ["S#", "Employee Code", "Employee Name", "Designation", "Department", *chosen, "Additions", "Deductions", "Income Tax", "FnF Total", "Status"], table, note=note)


# ---- Leave Request --------------------------------------------------------------------------------------------------


def leave_days(values: dict[str, Any]) -> tuple[date | None, date | None]:
    return leave_service.parse_day(str(values.get("FromDate") or "")), leave_service.parse_day(str(values.get("ToDate") or values.get("FromDate") or ""))


@report("leaveRequest")
def leave_request(ctx: Ctx) -> Result:
    """Leave Request: every leave request of the selected employees that overlaps From Date .. To Date (a leave starting before the range and ending inside it counts).

    The Status filter has its own key; the imported leave (one request per leave, loaded from Attendance Detail) is listed like any other."""
    people = {str(e.id): e for e in scope(ctx)}
    low, high, status, kind = ctx.day("from_date"), ctx.day("to_date"), request_status(ctx), ctx.get("leave_type")
    if low and high and high < low:
        raise ReportError("To Date cannot be before From Date.")
    rows, outside = [], []
    for row in ctx.db.scalars(select(ListRecord).where(ListRecord.screen == "req:leave-request", ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        data = data_of(row)
        e = people.get(str(data.get("employeeId")))
        v = data.get("values") or {}
        if e is None or (status and row.status != status) or (kind and v.get("LeaveType") != kind):
            continue
        first, last = leave_days(v)
        last = last or first
        if low and high and first and last and (last < low or first > high):
            outside.append(first)
            continue
        rows.append((first or date.max, e.name, [e.code, e.name, e.station, dept(e), e.employee_group, e.designation, str(v.get("LeaveType") or ""), str(v.get("Duration") or ""), fmt(first), fmt(last),
                                                   str(v.get("Days") or ""), str(v.get("Reason") or ""), row.status, str(data.get("addedOn") or "")]))
    rows.sort(key=lambda item: (item[0], item[1]))
    note = ""
    if not rows and outside:
        note = (f"No leave request falls between {fmt(low)} and {fmt(high)}. {len(outside)} leave requests of this selection are between {fmt(min(outside))} and {fmt(max(outside))}: "
                "change From Date and To Date (both default to today).")
    elif not rows:
        note = "No leave request is stored for this selection."
    return Result("Leave Request", ["S#", "Emp Code", "Emp Name", "Station Name", "Department Name", "Emp Group", "Designation", "Leave Type", "Duration", "From", "To", "Days", "Reason", "Status", "Added On"],
                  numbered([item[2] for item in rows]), subtitle=f"From {fmt(low)} To {fmt(high)}" if low and high else "", note=note)


# ---- Leave Trend ----------------------------------------------------------------------------------------------------


def month_list(first: tuple[int, int], last: tuple[int, int]) -> list[tuple[int, int]]:
    out, (y, m) = [], first
    while (y, m) <= last and len(out) < 36:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def taken_by_month(ctx: Ctx, ids: set[int], months: set[tuple[int, int]]) -> dict[tuple[int, int, int, str], Decimal]:
    """(employee, year, month, leave type) -> days of approved leave. A leave over a month end is split by calendar days. A monthly Leave Balance import that shows more availed days
    than the requests for the same employee, month and type wins (the import also holds leave that has no request row); the two are never added together."""
    taken: dict[tuple[int, int, int, str], Decimal] = defaultdict(Decimal)
    wanted = {str(i) for i in ids}
    for row in ctx.db.scalars(select(ListRecord).where(ListRecord.screen == leave_service.LEAVE_SCREEN, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        data = data_of(row)
        if row.status not in leave_service.APPROVED or str(data.get("employeeId")) not in wanted:
            continue
        v = data.get("values") or {}
        first, last = leave_days(v)
        if not first:
            continue
        last = last if last and last >= first else first
        span = (last - first).days + 1
        days = engine.money(v.get("Days")) if str(v.get("Days") or "").strip() else Decimal(span)
        counted: dict[tuple[int, int], int] = defaultdict(int)
        for offset in range(span):
            day = first + timedelta(days=offset)
            counted[(day.year, day.month)] += 1
        for (y, m), n in counted.items():
            if (y, m) in months:
                taken[(int(data["employeeId"]), y, m, str(v.get("LeaveType") or ""))] += days * Decimal(n) / Decimal(span)
    for b in ctx.db.scalars(select(LeaveBalance).where(LeaveBalance.employee_id.in_(list(ids) or [0]))):
        if (b.period_year, b.period_month) not in months:
            continue
        for key, value in (b.figures or {}).items():
            if key.endswith(" - Availed Leave") and value:
                slot = (b.employee_id or 0, b.period_year, b.period_month, key[: -len(" - Availed Leave")])
                taken[slot] = max(taken[slot], engine.money(value))
    return taken


def leave_types(ctx: Ctx, seen: set[str]) -> list[str]:
    names = {str(r.cells[0]) for r in records(ctx.db, "catalog-leave-type") if r.cells and r.cells[0]} | {t for t in seen if t}
    if ctx.get("leave_type"):
        names = {ctx.get("leave_type")}
    names = names or set(TREND_ORDER)
    return sorted(names, key=lambda n: (TREND_ORDER.index(n) if n in TREND_ORDER else len(TREND_ORDER), n))


def figure(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01")))


@report("leaveTrend")
def leave_trend(ctx: Ctx) -> Result:
    """Leave Trend (Graphical): days of approved leave per month and leave type, as a chart and a table.

    Leave Trend Type: Individual (one block per employee with leave; one Employee gives the personal chart), Department wise (a block and a chart line per department),
    Company wise (the whole selection). Month and Year start the range; the optional To Month and To Year end it (the same month when left on ALL)."""
    year, month = ctx.get("year") or str(ctx.today.year), ctx.get("month") or MONTHS[ctx.today.month - 1]
    first, last = _ym(year, month), _ym(ctx.get("to_year") or year, ctx.get("to_month") or month)
    if last < first:
        raise ReportError("The last month cannot be before the first month.")
    months = month_list(first, last)
    kind = ctx.get("leave_trend_type") or "Individual Leave Trend"
    people = scope(ctx)
    taken = taken_by_month(ctx, {e.id for e in people}, set(months))
    types = leave_types(ctx, {k[3] for k in taken})
    labels = [f"{MONTHS[m - 1]} {y}" for y, m in months]
    subtitle = f"From {labels[0]} to {labels[-1]}"
    by_employee = {e.id: e for e in people}

    def amount(ids: set[int], y: int, m: int, name: str) -> Decimal:
        return sum((v for (i, yy, mm, t), v in taken.items() if i in ids and yy == y and mm == m and t == name), Decimal(0))

    def block(ids: set[int], start: int) -> list[list[str]]:
        return [[str(start + n), labels[n], *[num(amount(ids, y, m, name)) for name in types]] for n, (y, m) in enumerate(months)]

    def series_by_type(ids: set[int]) -> list[dict[str, Any]]:
        return [{"name": name, "values": [figure(amount(ids, y, m, name)) for y, m in months]} for name in types]

    columns = ["S#", "Month", *types]
    chart_type = "line" if len(months) > 1 else "bar"
    rows: list[list[str]] = []
    headers: dict[int, str] = {}
    notes: list[str] = []
    if not people:
        return Result("Leave Trend Report", columns, [], subtitle=subtitle, note="No employee matches the filters.")
    if kind.lower().startswith("company"):
        ids = {e.id for e in people}
        rows = block(ids, 1)
        chart = {"type": chart_type, "title": "Leave trend, whole company", "labels": labels, "series": series_by_type(ids)}
    elif kind.lower().startswith("department"):
        groups: dict[str, set[int]] = defaultdict(set)
        for e in people:
            groups[dept(e) or "--"].add(e.id)
        used = {name: ids for name, ids in sorted(groups.items()) if any(k[0] in ids for k in taken)}
        for name, ids in used.items():
            headers[len(rows)] = f"Department : {name}"
            rows.extend(block(ids, 1))
        chart = {"type": chart_type, "title": "Leave days by department", "labels": labels,
                 "series": [{"name": name, "values": [figure(sum((amount(ids, y, m, t) for t in types), Decimal(0))) for y, m in months]} for name, ids in used.items()]}
        if len(used) < len(groups):
            notes.append(f"{len(groups) - len(used)} departments with no leave in the period are not shown.")
    else:
        with_leave = [e for e in people if any(k[0] == e.id for k in taken)]
        listed = people if len(people) == 1 else with_leave
        for e in listed:
            headers[len(rows)] = " | ".join([f"Code : {e.code}", f"Name : {e.name}", f"Station : {e.station}", f"Designation : {e.designation}", f"Group : {e.employee_group}", f"Department : {dept(e)}", f"Punch Code : {e.punch}"])
            rows.extend(block({e.id}, 1))
        ids = {e.id for e in listed}
        title = f"Leave trend of {listed[0].name}" if len(listed) == 1 else f"Leave trend of {len(listed)} employees"
        chart = {"type": chart_type, "title": title, "labels": labels, "series": series_by_type(ids)}
        if len(people) > 1:
            notes.append(f"{len(with_leave)} of {len(people)} employees have approved leave in the period and are listed; choose one Employee for a personal chart.")
    if not any(k for k in taken):
        notes.append("No approved leave in the period.")
    return Result("Leave Trend Report", columns, rows, subtitle=subtitle, note=" ".join(notes), headers=headers, chart=chart)

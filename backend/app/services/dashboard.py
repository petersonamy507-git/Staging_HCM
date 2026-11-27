"""Dashboard numbers computed from the application's tables: attendance of a day, payroll totals, headcount breakdowns, org tree.

Scope filters are comma separated lists (the dashboard filter card is multi-select); an empty value means everything.
"""

from __future__ import annotations

import calendar
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AttendanceDay, Employee, EmployeeSalary, LeaveQuota, ListRecord, Payslip, WorkSchedule
from app.services import access, attendance as att
from app.services import leave as leave_service
from app.services import payroll as engine
from app.services import positions as positions_service
from app.services import reports as report_service

SCOPE_KEYS = {"country": "country", "province": "province", "city": "city", "area": "area", "station": "station", "sub_department": "sub_department", "employee_group": "employee_group"}
MAX_CELLS = 50_000


def _values(raw: str | None) -> set[str]:
    return {item.strip() for item in (raw or "").split(",") if item.strip() and item.strip() not in ("--ALL--", "ALL")}


def scope(db: Session, params: dict[str, str]) -> list[Employee]:
    """Active employees inside the multi-select filters of the dashboard."""
    wanted = {column: _values(params.get(key)) for key, column in SCOPE_KEYS.items()}
    departments, designations = _values(params.get("department")), _values(params.get("designation"))
    out = []
    for employee in db.scalars(select(Employee).where(Employee.account_status == "Active").order_by(Employee.name)):
        if any(values and getattr(employee, column) not in values for column, values in wanted.items()):
            continue
        if departments and report_service.dept(employee) not in departments:
            continue
        if designations and employee.designation not in designations:
            continue
        out.append(employee)
    return out


def options(db: Session) -> dict[str, list[str]]:
    """Values for the filter card's dropdowns."""
    employees = list(db.scalars(select(Employee).where(Employee.account_status == "Active")))
    pick = lambda getter: sorted({getter(e) for e in employees if getter(e) and getter(e) != "--"})  # noqa: E731
    return {"employee_status": pick(lambda e: e.employment_status), "country": pick(lambda e: e.country), "province": pick(lambda e: e.province), "city": pick(lambda e: e.city), "area": pick(lambda e: e.area),
            "station": pick(lambda e: e.station), "department": pick(report_service.dept), "sub_department": pick(lambda e: e.sub_department),
            "employee_group": pick(lambda e: e.employee_group), "designation": pick(lambda e: e.designation), "religion": pick(lambda e: str((e.profile or {}).get("Religion") or ""))}


def rows_of(counter: Counter | dict, limit: int | None = None) -> list[list[Any]]:
    items = sorted(counter.items(), key=lambda kv: (-float(kv[1]), str(kv[0])))
    return [[str(k), v] for k, v in (items[:limit] if limit else items)]


# ---- attendance ---------------------------------------------------------------------------------------------------


def _day(db: Session, employees: list[Employee], on: date) -> dict[int, tuple[att.Plan | None, AttendanceDay | None, att.DayResult]]:
    ids = [e.id for e in employees]
    table, holidays = att.shifts(db), leave_service.holidays(db)
    plans, punched, taken = att.plan(db, ids, on, on), att.punches(db, ids, on, on), att.leaves(db, ids, on, on)
    return {e.id: (plans.get((e.id, on)), punched.get((e.id, on)), att.evaluate(on, plans.get((e.id, on)), punched.get((e.id, on)), holidays, taken.get((e.id, on)), table, date.today(), e.station)) for e in employees}


def attendance_overview(db: Session, employees: list[Employee], on: date, quick: str, group_by: str, status: str, quick_on: date | None = None, activity_on: date | None = None, summary_on: date | None = None) -> dict[str, Any]:
    """Overall Attendance is for `on`; Quick View, In/Out Activity and the department summary each have their own day (default: `on`)."""
    cache: dict[date, Any] = {}

    def evaluated_on(day: date | None):
        day = day or on
        if day not in cache:
            cache[day] = _day(db, employees, day)
        return cache[day]

    evaluated = evaluated_on(on)
    quick_day = evaluated_on(quick_on)
    count = Counter()
    exempted = {str(r.cells[0].get("employeeId")) for r in db.scalars(select(ListRecord).where(ListRecord.screen == "req:exemption-request")) if r.cells and isinstance(r.cells[0], dict)
                and r.status in engine.APPROVED and leave_service.parse_day((r.cells[0].get("values") or {}).get("Date")) == on and (r.cells[0].get("values") or {}).get("FlagType") == "Absent"}
    for e in employees:
        res = evaluated[e.id][2]
        count["present"] += att.is_present(res.status)
        count["absent"] += res.status == "Absent"
        count["exempted"] += res.status == "Absent" and str(e.id) in exempted
        count["holiday"] += res.status in ("Holiday", "Gazetted Holiday")
        count["leave"] += res.status in ("Leave", "Half Day Leave", "Quarter Day Leave")
        count["late"] += "Late" in res.flags
        count["missing"] += res.status in ("Missing Attendance", "Missing Att On Holiday")
    overall = [["Total Employees", len(employees)], ["Present Employees", count["present"]], ["Absent Employees", count["absent"]], ["Exempted Absent Employees", count["exempted"]],
               ["Holiday Employees", count["holiday"]], ["Leave Employees", count["leave"]], ["Late Employees", count["late"]], ["Missing Entries", count["missing"]]]

    def matches(res: att.DayResult) -> bool:
        return quick in res.flags or {"Leave": res.status == "Leave", "Half Day Leave": res.status == "Half Day Leave", "Quarter Day Leave": res.status == "Quarter Day Leave", "Absent": res.status == "Absent"}.get(quick, False)
    quick_rows = [[e.name, e.code, report_service.dept(e)] for e in employees if matches(quick_day[e.id][2])]

    in_out = []
    in_out_day = evaluated_on(activity_on)
    for e in employees:
        plan, punch, res = in_out_day[e.id]
        if punch and (punch.time_in or punch.time_out):
            in_out.append([e.name, report_service.dept(e), e.designation, e.station, punch.time_in or "--", punch.time_out or "--"])
    available = [row for row in in_out if row[5] == "--"]

    groups = sorted({(report_service.dept(e) if group_by == "Department Wise" else e.designation) or "--" for e in employees})
    pivot: dict[str, Counter] = defaultdict(Counter)
    summary_day = evaluated_on(summary_on)
    for e in employees:
        plan, punch, res = summary_day[e.id]
        key = (report_service.dept(e) if group_by == "Department Wise" else e.designation) or "--"
        hit = {"Present": att.is_present(res.status), "Available": bool(punch and punch.time_in and not punch.time_out), "Leave": res.status in ("Leave", "Half Day Leave")}.get(status, False)
        if hit:
            pivot[e.station or "--"][key] += 1
    summary = [[station, sum(c.values()), *[c.get(g, 0) for g in groups]] for station, c in sorted(pivot.items())]
    return {"overall": overall, "quick": quick_rows, "people": sorted({e.name for e in employees}), "in_out": in_out, "available": available, "summary": {"groups": groups, "rows": summary}, "reminders": reminders(db, employees)}


def _confirmations_due(employees: list[Employee], today: date) -> list[str]:
    """Employees on probation whose probation (90 days, or their Expected Confirmation Days) ends within 15 days or is already over, soonest first."""
    due = []
    for e in employees:
        if not e.employment_status.lower().startswith("probation"):
            continue
        joined = leave_service.parse_day(e.joining_date)
        if not joined:
            continue
        try:
            days = int(float(((e.profile or {}).get("ExpectedConfirmationDays") or 90)))
        except (TypeError, ValueError):
            days = 90
        ends = joined + timedelta(days=days)
        left = (ends - today).days
        if left <= 15:
            due.append((ends, f"{e.name} probation {'is over since' if left < 0 else 'ends on'} {ends.strftime('%d-%b-%Y')} ({abs(left)} day(s) {'ago' if left < 0 else 'left'}): confirm or extend"))
    return [text for _, text in sorted(due)]


EXPIRIES = {"Contract expired": ("ContractEndDate", "Contract"), "CNIC expired": ("CnicExpiryDate", "CNIC"), "VISA expired": ("VisaExpiryDate", "Visa"), "Passport expired": ("PassportExpiryDate", "Passport"),
            "Emirates ID Expired": ("EmiratesIDExpiryDate", "Emirates ID"), "Health Insurance Policy Expired": ("HealthInsurancePolicyExpiryDate", "Health insurance"), "Certificate Expired": ("CertificateExpiryDate", "Certificate")}
RETIREMENT_AGE = 60
EXPIRY_WINDOW_DAYS = 30


def _expiring(employees: list[Employee], key: str, label: str, today: date) -> list[str]:
    """Employees whose document or contract date falls within the next 30 days or has passed (still-active people only), soonest first."""
    due = []
    for e in employees:
        ends = leave_service.parse_day(str((e.profile or {}).get(key) or ""))
        if ends and (ends - today).days <= EXPIRY_WINDOW_DAYS:
            left = (ends - today).days
            due.append((ends, f"{e.name} {label} {'expired on' if left < 0 else 'expires on'} {ends.strftime('%d-%b-%Y')} ({abs(left)} day(s) {'ago' if left < 0 else 'left'})"))
    return [text for _, text in sorted(due)]


def reminders(db: Session, employees: list[Employee]) -> dict[str, list[str]]:
    today = date.today()
    scheduled = {row[0] for row in db.execute(select(WorkSchedule.employee_id).where(WorkSchedule.year == today.year, WorkSchedule.month == today.month))}
    quota = {row[0] for row in db.execute(select(LeaveQuota.employee_id))}
    salaries = {row[0]: row[1] for row in db.execute(select(EmployeeSalary.employee_id, EmployeeSalary.payroll_setup))}
    start = today - timedelta(days=2)
    absent_run = []
    if len(employees) * 3 <= MAX_CELLS:
        ids = [e.id for e in employees]
        table, holidays = att.shifts(db), leave_service.holidays(db)
        plans, punched, taken = att.plan(db, ids, start, today), att.punches(db, ids, start, today), att.leaves(db, ids, start, today)
        for e in employees:
            if all(att.evaluate(d, plans.get((e.id, d)), punched.get((e.id, d)), holidays, taken.get((e.id, d)), table, today, e.station).status == "Absent" for d in att.days_between(start, today)):
                absent_run.append(f"{e.name} was absent for consecutive 3 days")
    retiring = []
    for e in employees:
        born = leave_service.parse_day(e.birthday)
        if born and (retires := date(born.year + RETIREMENT_AGE, born.month, born.day if born.month != 2 or born.day != 29 else 28)) and (retires - today).days <= EXPIRY_WINDOW_DAYS:
            retiring.append((retires, f"{e.name} {'retired on' if retires <= today else 'retires on'} {retires.strftime('%d-%b-%Y')}"))
    open_positions = [f"{item['designation']} ({item['department'] or 'any department'}): {item['vacant']} vacant" for item in positions_service.summary(db)["items"] if item["vacant"] > 0]
    out: dict[str, list[str]] = {
        "Salary of employee not created": [f"{e.name} Salary is not created yet!" for e in employees if e.id not in salaries],
        "Absent for consecutive 3 days": absent_run,
        "Schedule of month is not created": [f"{e.name} Schedule of {calendar.month_name[today.month]} is not created yet!" for e in employees if e.id not in scheduled],
        "Confirmation of employee is pending": _confirmations_due(employees, today),
        "Employee leave quota is pending": [f"{e.name} Leave quota is not created yet!" for e in employees if e.id not in quota],
        "Contract expired": _expiring(employees, *EXPIRIES["Contract expired"], today),
        "Employee retired": [text for _, text in sorted(retiring)],
        "CNIC expired": _expiring(employees, *EXPIRIES["CNIC expired"], today),
        "VISA expired": _expiring(employees, *EXPIRIES["VISA expired"], today),
        "Open Position(s)": open_positions,
        "Passport expired": _expiring(employees, *EXPIRIES["Passport expired"], today),
        "Emirates ID Expired": _expiring(employees, *EXPIRIES["Emirates ID Expired"], today),
        "Health Insurance Policy Expired": _expiring(employees, *EXPIRIES["Health Insurance Policy Expired"], today),
        "unmapped Payroll setup Employees": [f"{e.name} has no payroll setup" for e in employees if e.id in salaries and not (salaries[e.id] or "").strip()],
        "Certificate Expired": _expiring(employees, *EXPIRIES["Certificate Expired"], today),
        "PF Contribution Pending": [],
    }
    return out


def attendance_entries(db: Session, employees: list[Employee], start: date, end: date, kind: str) -> list[list[str]]:
    if (end - start).days >= 31 or len(employees) * ((end - start).days + 1) > MAX_CELLS:
        raise report_service.ReportError("Choose at most 31 days, or narrow the filters.")
    ids = [e.id for e in employees]
    table, holidays = att.shifts(db), leave_service.holidays(db)
    plans, punched, taken = att.plan(db, ids, start, end), att.punches(db, ids, start, end), att.leaves(db, ids, start, end)
    wanted = ("Missing Attendance", "Missing Att On Holiday") if kind == "missing" else ("Absent",)
    rows = []
    for d in att.days_between(start, end):
        for e in employees:
            res = att.evaluate(d, plans.get((e.id, d)), punched.get((e.id, d)), holidays, taken.get((e.id, d)), table, date.today(), e.station)
            if res.status in wanted:
                punch = punched.get((e.id, d))
                rows.append([d.strftime("%d/%b/%Y"), e.name, punch.time_in if punch and punch.time_in else "--", punch.time_out if punch and punch.time_out else "--", res.status, e.username])
    return rows


# ---- payroll -----------------------------------------------------------------------------------------------------


def _slips(db: Session, employees: list[Employee], year: int | None, month: int | None) -> list[tuple[Payslip, Employee]]:
    by_id = {e.id: e for e in employees}
    stmt = select(Payslip).where(Payslip.employee_id.in_(list(by_id) or [0]), Payslip.status != "Rejected")
    if year:
        stmt = stmt.where(Payslip.year == year)
    if month:
        stmt = stmt.where(Payslip.month == month)
    return [(s, by_id[s.employee_id]) for s in db.scalars(stmt)]


def payroll_card(db: Session, employees: list[Employee], card: str, year: int | None, month: int | None) -> dict[str, Any]:
    months = calendar.month_name
    if card == "yearly":
        totals: Counter = Counter()
        for s, _e in _slips(db, employees, None, None):
            totals[s.year] += s.net
        return {"rows": [[str(k), str(v)] for k, v in sorted(totals.items())], "chart": "bar"}
    slips = _slips(db, employees, year, month)
    if card == "monthly":
        totals = Counter()
        for s, _e in slips:
            totals[s.month] += s.net
        return {"rows": [[months[m], str(totals[m])] for m in sorted(totals)], "chart": "area"}
    group_of: dict[str, Callable[[Employee], str]] = {"station": lambda e: e.station, "department": report_service.dept, "designation": lambda e: e.designation}
    for name, getter in group_of.items():
        if card in (f"high-{name}", f"{name}-wise"):
            best: dict[str, Decimal] = defaultdict(Decimal)
            for s, e in slips:
                key = getter(e) or "--"
                best[key] = max(best[key], s.net) if card.startswith("high") else best[key] + s.net
            ranked = sorted(best.items(), key=lambda kv: -kv[1])
            return {"rows": [[k, str(v)] for k, v in ranked], "chart": "pie" if card.endswith("wise") else "none"}
    if card == "breakdown":
        totals = Counter()
        for s, _e in slips:
            for key in ("earnings", "additions", "deductions"):
                for label, amount in (s.lines or {}).get(key) or []:
                    totals[str(label)] += engine.money(amount)
            totals["Income Tax"] += s.tax
        return {"rows": [[k, str(v)] for k, v in sorted(totals.items(), key=lambda kv: -kv[1])], "chart": "bar"}
    if card == "ranges":
        edges = [0, 10000, 30000, 60000, 90000, 120000, 150000, 180000, 210000, 240000, 270000, 300000]
        counts: Counter = Counter()
        for s in db.scalars(select(EmployeeSalary).where(EmployeeSalary.employee_id.in_([e.id for e in employees] or [0]))):
            gross = float(s.monthly_gross)
            for low, high in zip(edges, edges[1:] + [None]):
                if gross >= low and (high is None or gross < high):
                    counts[f"{low}-{high}" if high else f"{low}+"] += 1
        order = [f"{low}-{high}" if high else f"{low}+" for low, high in zip(edges, edges[1:] + [None])]
        return {"rows": [[label, str(counts[label])] for label in order if counts[label]], "chart": "none"}
    if card == "statistics":
        nets = [s.net for s, _e in slips if s.net > 0]
        return {"rows": [["Greatest Paid Salary", str(max(nets, default=0))], ["Lowest Paid Salary", str(min(nets, default=0))]], "chart": "none"}
    raise report_service.ReportError(f"Unknown payroll card {card}.")


# ---- employee matrix ---------------------------------------------------------------------------------------------


NOT_SET = "Not Set"


def _last_unset(rows: list[list[Any]]) -> list[list[Any]]:
    """The people with nothing filled in are listed last, not wherever their count falls."""
    return [row for row in rows if row[0] != NOT_SET] + [row for row in rows if row[0] == NOT_SET]


def matrix(db: Session, employees: list[Employee]) -> dict[str, Any]:
    today = date.today()
    count = lambda getter: Counter(((getter(e) or "").strip() if (getter(e) or "").strip() != "--" else "") or NOT_SET for e in employees)  # noqa: E731
    ages: Counter = Counter()
    for e in employees:
        born = leave_service.parse_day(e.birthday)
        if not born:
            continue
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        ages["Under 18" if age < 18 else "18-24" if age <= 24 else "25-30" if age <= 30 else "31-40" if age <= 40 else "41-50" if age <= 50 else "Over 50"] += 1
    gender = Counter(((e.profile or {}).get("Gender") or "Not set") for e in employees)
    everyone = list(db.scalars(select(Employee)))
    # An employee exits in the year of their leaving date: the one on their record, or the one of an approved exit request.
    left_on: dict[int, date] = {}
    for e in everyone:
        day = leave_service.parse_day(str((e.profile or {}).get("LeavingDate") or ""))
        if day and e.account_status != "Active":
            left_on[e.id] = day
    for r in db.scalars(select(ListRecord).where(ListRecord.screen == "req:employee-exit", ListRecord.is_deleted.is_(False))):
        if r.cells and isinstance(r.cells[0], dict) and r.status in engine.APPROVED and str(r.cells[0].get("employeeId") or "").isdigit():
            day = leave_service.parse_day((r.cells[0].get("values") or {}).get("LeavingDate"))
            if day:
                left_on.setdefault(int(r.cells[0]["employeeId"]), day)
    exits: Counter = Counter(day.year for day in left_on.values())
    joins: Counter = Counter()
    for e in everyone:
        joined = leave_service.parse_day(e.joining_date)
        if joined:
            joins[joined.year] += 1
    years = sorted(set(joins) | set(exits) | {today.year}, reverse=True)[:10]
    table, previous = [], sum(n for y, n in joins.items() if y < min(years)) - sum(n for y, n in exits.items() if y < min(years))
    for year in sorted(years):
        total = previous + joins[year] - exits[year]
        retention = (total - joins[year]) / previous * 100 if previous else 100
        table.append({"year": year, "previous": previous, "joined": joins[year], "total": total, "exits": exits[year], "retention": f"{max(retention, 0):.2f} %", "turnover": f"{(exits[year] / total * 100 if total else 0):.2f} %"})
        previous = total
    return {
        "station": _last_unset(rows_of(count(lambda e: e.station))), "gender": rows_of(gender), "department": _last_unset(rows_of(count(report_service.dept))),
        "status": _last_unset(rows_of(count(lambda e: e.employment_status))), "designation": _last_unset(rows_of(count(lambda e: e.designation), 60)),
        "age": [[label, ages.get(label, 0)] for label in ("Under 18", "18-24", "25-30", "31-40", "41-50", "Over 50")],
        "group": _last_unset(rows_of(count(lambda e: e.employee_group))), "years": list(reversed(table)), "total": len(employees),
        "without_leaving_date": sum(1 for e in everyone if e.account_status != "Active" and e.id not in left_on),
    }


# ---- organogram --------------------------------------------------------------------------------------------------


def organogram(db: Session, employees: list[Employee], parent: int | None) -> list[dict[str, Any]]:
    """Direct reports of `parent`, or the roots (people whose manager is not an employee in scope). `reports_to` holds "Name (code)"."""
    by_code = {e.code: e for e in employees}
    children: dict[int, list[Employee]] = defaultdict(list)
    roots = []
    for e in employees:
        text = e.reports_to or ""
        code = text[text.rfind("(") + 1:text.rfind(")")].strip() if "(" in text else ""
        manager = by_code.get(code) or next((m for m in employees if m.name == text.strip()), None) if text else None
        if manager and manager.id != e.id:
            children[manager.id].append(e)
        else:
            roots.append(e)
    chosen = children.get(parent, []) if parent is not None else roots
    return [{"id": e.id, "name": e.name, "code": e.code, "designation": e.designation, "department": report_service.dept(e), "reports": len(children.get(e.id, []))} for e in sorted(chosen, key=lambda x: (-len(children.get(x.id, [])), x.name))]


# ---- ESS (the signed-in employee's own dashboard) ----------------------------------------------------------------


def _clock() -> str:
    from datetime import datetime

    return datetime.now().strftime("%H:%M")


def _cycle_end_month(day: date, cycle: int) -> date:
    """The first of the month whose pay cycle this day is in: 29 Oct is in the November cycle (26 Oct - 25 Nov) when cycles start on the 26th."""
    if cycle > 1 and day.day >= cycle:
        return date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    return date(day.year, day.month, 1)


def _month_of(text: str | None, fallback: date) -> date:
    try:
        year, month = (int(part) for part in (text or "").split("-"))
        return date(year, month, 1)
    except ValueError:
        return date(fallback.year, fallback.month, 1)


def _code_of(label: str) -> str:
    """'Name (CODE)' -> 'CODE' (how an employee's manager is written on the record)."""
    found = re.search(r"\(([^()]+)\)\s*$", label or "")
    return found.group(1).strip() if found else ""


def _person(e: Employee) -> dict[str, Any]:
    return {"id": e.id, "name": e.name, "code": e.code, "designation": e.designation if e.designation != "--" else "", "department": report_service.dept(e), "station": e.station}


def team_of(db: Session, employee: Employee) -> dict[str, Any]:
    """The people who report to this employee and the employee they report to."""
    manager_code = _code_of(employee.reports_to)
    manager = db.scalar(select(Employee).where(Employee.code == manager_code)) if manager_code else None
    members = [e for e in db.scalars(select(Employee).where(Employee.account_status == "Active", Employee.reports_to.like(f"%({employee.code})"))) if _code_of(e.reports_to) == employee.code and e.id != employee.id]
    return {"manager": _person(manager) if manager else None, "members": [_person(e) for e in sorted(members, key=lambda e: e.name)]}


def viewable(db: Session, user: Any, me: Employee | None) -> list[Employee]:
    """Whose attendance graph this login may look at: HR everybody, a manager their team, anybody else only themselves."""
    if me is None:
        return []
    if access.allows(user, "approve:request"):
        return list(db.scalars(select(Employee).where(Employee.account_status == "Active").order_by(Employee.name)))
    team = [e for e in db.scalars(select(Employee).where(Employee.account_status == "Active", Employee.reports_to.like(f"%({me.code})"))) if _code_of(e.reports_to) == me.code]
    return [me, *sorted(team, key=lambda e: e.name)]


def _shift_hours(day: date, punch: AttendanceDay | None, res: att.DayResult) -> float:
    """Hours of this day worked inside the scheduled shift (time before the shift starts or after it ends does not count)."""
    if not punch or not res.schedule_in or not att.valid_time(res.schedule_in) or not res.schedule_out or not att.valid_time(res.schedule_out):
        return 0.0
    start = datetime.combine(day, datetime.strptime(res.schedule_in, "%H:%M").time())
    length = att._minutes(res.schedule_out) - att._minutes(res.schedule_in)
    end = start + timedelta(minutes=length + 1440 if length <= 0 else length)
    came, left = att._stamp(punch.date_in, day, punch.time_in), att._stamp(punch.date_out, day, punch.time_out)
    if not came or not left:
        return 0.0
    if left <= came:
        left += timedelta(days=1)
    return round(max(0.0, (min(end, left) - max(start, came)).total_seconds() / 3600), 2)


REQUEST_STATUS_COLUMN = {"Pending": "pending", "Approved": "approved", "Forcefully Approved": "approved", "Rejected": "rejected", "Cancelled": "cancelled"}


def _filed_attendance_requests(db: Session, employee_id: int) -> dict[str, str]:
    """The days this employee already filed an Attendance Request for, with its state: "Approved" or "Applied" (still pending). Rejected and cancelled ones do not count, so the day can be applied for again."""
    found: dict[str, str] = {}
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == "req:attendance-request", ListRecord.status.in_(("Pending", "Approved", "Forcefully Approved")), ListRecord.is_deleted.is_(False))):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        day = str((data.get("values") or {}).get("AttendanceDate") or "")[:10]
        if str(data.get("employeeId")) == str(employee_id) and day:
            state = "Approved" if row.status != "Pending" else "Applied"
            if found.get(day) != "Approved":
                found[day] = state
    return found


def request_stats(db: Session, user: Any, employee: Employee | None) -> list[dict[str, Any]]:
    """What this person asked for, by kind: how many in all and how many were approved, pending, rejected or cancelled."""
    table: dict[str, Counter] = defaultdict(Counter)
    for row in db.scalars(select(ListRecord).where(ListRecord.screen.like("req:%"), ListRecord.is_deleted.is_(False))):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if data.get("requesterId") != user.id and not (employee and str(data.get("employeeId")) == str(employee.id) and data.get("requesterId") not in (0, None)):
            continue
        counts = table[row.screen.removeprefix("req:")]
        counts["applied"] += 1
        counts[REQUEST_STATUS_COLUMN.get(row.status, "pending")] += 1
    return [{"screen": screen, "applied": c["applied"], "approved": c["approved"], "pending": c["pending"], "rejected": c["rejected"], "cancelled": c["cancelled"]} for screen, c in sorted(table.items())]


def approvals_waiting(db: Session, user: Any) -> list[dict[str, Any]]:
    """What is waiting for this login's decision, by kind: requests whose current approver they are, and payslips when they approve payroll."""
    from app.api.v1.endpoints.requests import _actor_level  # the same rule the request lists use for "awaiting me"

    counts: Counter = Counter()
    for row in db.scalars(select(ListRecord).where(ListRecord.screen.like("req:%"), ListRecord.status == "Pending", ListRecord.is_deleted.is_(False))):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if _actor_level(data, user) is not None:
            counts[row.screen.removeprefix("req:")] += 1
    out = [{"screen": screen, "count": n} for screen, n in sorted(counts.items())]
    if access.allows(user, "approve:payroll"):
        for kind, key in (("Salary", "payslips"), ("FnF", "final-settlement")):
            n = db.scalar(select(func.count()).select_from(Payslip).where(Payslip.status == "Pending", Payslip.payslip_type == kind)) or 0
            out.append({"screen": key, "count": n})
    return out


def ess_overview(db: Session, user: Any, month: str | None = None, employee_id: int | None = None) -> dict[str, Any]:
    """The signed-in employee's dashboard. The attendance parts are for one month (this month unless asked, or the last month with
    attendance loaded when this month has none yet) and may be for another employee the login is allowed to look at. Days after the
    last loaded attendance day are shown as "No Data", never as absences."""
    me = db.get(Employee, user.employee_id) if user.employee_id else None
    today = date.today()
    shown_day, loaded = att.effective_day(db, today)
    cycle = att.cycle_start_day(db)  # 26 = the month runs from the 26th to the 25th, like payroll and Attendance Close
    start = _month_of(month, _cycle_end_month(shown_day, cycle))  # the month a cycle is named after is the one it ends in
    first, last = att.period_of(cycle, start.year, start.month)
    cutoff = min(last, loaded or today)  # the last day whose attendance counts
    allowed = viewable(db, user, me)
    employee = me
    if employee_id is not None and me is not None and employee_id != me.id:
        employee = next((e for e in allowed if e.id == employee_id), None)
        if employee is None:
            raise report_service.ReportError("You cannot view that employee's attendance.")
    base: dict[str, Any] = {
        "employee": None, "days": [], "weeks": [], "summary": [], "missing": [], "leave": [], "requests": [], "request_stats": [], "approvals": [], "payslips": [], "celebrations": {"birthdays": [], "anniversaries": []},
        "signed": {}, "team": {"manager": None, "members": []}, "info": [], "people": [[e.id, f"{e.name} ({e.code})"] for e in allowed] if len(allowed) > 1 else [],
        "viewing": None, "has_shift": True, "month": start.strftime("%Y-%m"), "month_label": start.strftime("%b %Y"), "cycle_start": cycle, "period": [first.isoformat(), last.isoformat()],
        "data_through": str(loaded) if loaded else "", "is_current": (start.year, start.month) == (_cycle_end_month(today, cycle).year, _cycle_end_month(today, cycle).month),
    }
    for e in db.scalars(select(Employee).where(Employee.account_status == "Active")):
        born, joined = leave_service.parse_day(e.birthday), leave_service.parse_day(e.joining_date)
        if born and (born.month, born.day) == (today.month, today.day):
            base["celebrations"]["birthdays"].append(e.name)
        if joined and joined.year < today.year and (joined.month, joined.day) == (today.month, today.day):
            base["celebrations"]["anniversaries"].append(f"{e.name} ({today.year - joined.year} yr)")
    counts: Counter = Counter()
    for row in db.scalars(select(ListRecord).where(ListRecord.screen.like("req:%"), ListRecord.status == "Pending", ListRecord.is_deleted.is_(False))):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if data.get("requesterId") == user.id:
            counts[row.screen.removeprefix("req:")] += 1
    base["requests"] = [[screen, n] for screen, n in sorted(counts.items())]
    base["request_stats"] = request_stats(db, user, me)
    base["approvals"] = approvals_waiting(db, user)
    if me is None or employee is None:
        return base

    profile = me.profile or {}
    base["employee"] = {**_person(me), "photo": profile.get("_photo") if isinstance(profile.get("_photo"), str) else ""}
    joined = leave_service.parse_day(me.joining_date)
    tenure = f" ({(today - joined).days // 365} Years)" if joined else ""
    base["info"] = [["Name", f"{me.name} ({me.code})"], ["Designation", me.designation], ["Department", report_service.dept(me)], ["Station", me.station], ["Reports To", re.sub(r"s*([^()]*)s*$", "", me.reports_to)],
                    ["Status", me.employment_status], ["Group", me.employee_group], ["Email", me.username], ["Mobile", str(profile.get("MobileNo") or "")],
                    ["Joining Date", (joined.strftime("%d-%B-%Y") + tenure) if joined else me.joining_date]]
    base["team"] = team_of(db, me)
    base["viewing"] = _person(employee)

    ids = [employee.id]
    table, holidays = att.shifts(db), leave_service.holidays(db)
    plans = att.plan(db, ids, first, last)  # the days from the 26th already follow this cycle month's schedule (attendance.plan)
    punched, taken = att.punches(db, ids, first, last), att.leaves(db, ids, first, last)
    totals: Counter = Counter()
    weekly: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    days = []
    base["has_shift"] = any(plan.shift for plan in plans.values())  # no shift assigned in the month: the attendance cards say "No Record Found"
    filed = _filed_attendance_requests(db, employee.id)
    for d in att.days_between(first, last):
        punch = punched.get((employee.id, d))
        res = att.evaluate(d, plans.get((employee.id, d)), punch, holidays, taken.get((employee.id, d)), table, today, employee.station)
        if loaded and d > cutoff and not punch:
            res = att.DayResult("")  # the attendance of this day has not been loaded: not an absence
        scheduled = 0
        if res.schedule_in and res.schedule_out and att.valid_time(res.schedule_in) and att.valid_time(res.schedule_out):
            length = att._minutes(res.schedule_out) - att._minutes(res.schedule_in)
            scheduled = length + 1440 if length <= 0 else length
        status = "Late" if "Late" in res.flags else "Early" if "Early" in res.flags else res.status
        days.append({"day": d.day, "month": d.strftime("%b"), "weekday": d.strftime("%a"), "hours": round(res.worked / 60, 2), "shift_hours": _shift_hours(d, punch, res), "scheduled": round(scheduled / 60, 2),
                     "status": status, "in": punch.time_in if punch and punch.time_in else "", "out": punch.time_out if punch and punch.time_out else "", "flags": res.flags})
        if d <= cutoff:
            totals[res.status] += 1
            totals["late"] += "Late" in res.flags
            totals["early"] += "Early" in res.flags
            week = (d - first).days // 7
            weekly[week][1] += res.worked
            weekly[week][0] += scheduled
        if base["has_shift"] and res.status in ("Missing Attendance", "Missing Att On Holiday", "Absent") and d < today and d <= cutoff:
            base["missing"].append([d.strftime("%d-%b-%Y"), res.status, punch.time_in if punch and punch.time_in else "--", punch.time_out if punch and punch.time_out else "--", d.isoformat(), filed.get(d.isoformat(), "")])
    paid = totals["Present"] + totals["Present On Holiday"] + totals["Missing Attendance"] + totals["Missing Att On Holiday"]  # a missing punch is still a day present
    base["days"] = days
    base["weeks"] = [[f"{i + 1}{['st', 'nd', 'rd'][i] if i < 3 else 'th'} Week", round(v[0] / 60, 2), round(v[1] / 60, 2)] for i, v in sorted(weekly.items())]
    base["summary"] = [["Present Days", paid], ["Absent Days", totals["Absent"]], ["Leave Days", totals["Leave"]], ["Half Day Leave", totals["Half Day Leave"]], ["Quarter Day Leave", totals["Quarter Day Leave"]],
                       ["Off Days", totals["Holiday"] + totals["Gazetted Holiday"]], ["Late Arrivals", totals["late"]], ["Early Departures", totals["early"]], ["Missing Entries", totals["Missing Attendance"]]]
    base["leave"] = [[line.leave_type, str(line.available)] for line in leave_service.summary(db, me.id, today)]
    base["payslips"] = [[s.id, f"{calendar.month_name[s.month]} {s.year}", str(s.net)] for s in db.scalars(select(Payslip).where(Payslip.employee_id == me.id, Payslip.status.in_(engine.APPROVED)).order_by(Payslip.year.desc(), Payslip.month.desc()).limit(12))]
    today_punch = att.punches(db, [me.id], today, today).get((me.id, today))
    base["signed"] = {"time_in": today_punch.time_in if today_punch else "", "time_out": today_punch.time_out if today_punch else "", "allowed": me.web_attendance}
    return base


MAX_PHOTO_CHARS = 250_000


PHOTO_SIGNATURES = {"png": bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]), "jpeg": bytes([0xFF, 0xD8, 0xFF]), "webp": b"RIFF", "gif": b"GIF8"}


def _is_picture(image: str) -> bool:
    """A real raster picture: a base64 data URL of a PNG, JPEG, WebP or GIF whose bytes start the way that format does (no SVG, no other 'image' text)."""
    import base64
    import binascii

    head, _, data = image.partition(",")
    kind = head.removeprefix("data:image/").removesuffix(";base64").replace("jpg", "jpeg")
    if len(image) > MAX_PHOTO_CHARS or not head.startswith("data:image/") or not head.endswith(";base64") or kind not in PHOTO_SIGNATURES:
        return False
    try:
        return base64.b64decode(data, validate=True).startswith(PHOTO_SIGNATURES[kind])
    except (binascii.Error, ValueError):
        return False


def set_photo(db: Session, user: Any, image: str) -> None:
    """The signed-in employee's own profile picture ('' clears it). Kept on the employee record as a small data URL."""
    employee = db.get(Employee, user.employee_id) if user.employee_id else None
    if employee is None:
        raise report_service.ReportError("Your login is not linked to an employee.")
    if image and not _is_picture(image):
        raise report_service.ReportError("Choose a picture (JPEG or PNG) under about 180 KB.")
    profile = dict(employee.profile or {})
    if image:
        profile["_photo"] = image
    else:
        profile.pop("_photo", None)
    employee.profile = profile


def mark_attendance(db: Session, user: Any) -> dict[str, str]:
    """Sign in, then sign out: the first mark of the day sets the in time, later marks move the out time."""
    employee = db.get(Employee, user.employee_id) if user.employee_id else None
    if employee is None:
        raise report_service.ReportError("Your login is not linked to an employee.")
    if not employee.web_attendance:
        raise report_service.ReportError("Web attendance is not allowed for you.")
    today, now = date.today(), _clock()
    row = db.scalar(select(AttendanceDay).where(AttendanceDay.employee_id == employee.id, AttendanceDay.day == today))
    if row is None:
        row = AttendanceDay(employee_id=employee.id, day=today, date_in=today, time_in=now, source="web", modified_by=user.full_name)
        db.add(row)
        state = "in"
    else:
        row.date_out, row.time_out, row.source, row.modified_by = today, now, row.source or "web", user.full_name
        state = "out"
    return {"state": state, "time": now}

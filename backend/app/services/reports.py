"""Report engine: one provider per report id, each returning a table built from what the application stores.

`GET /reports/{id}` hands a provider a `Ctx` (the employees matching the organisation filters, the other form values,
the ticked "Additional Report Fields" and the toggles) and gets a `Result` back. A report id without a provider is
answered as unsupported with the reason, never with made-up rows.
"""

from __future__ import annotations

import calendar
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Iterable

from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AttendanceDay, AuditLog, Employee, EmployeeSalary, LeaveBalance, LeaveQuota, ListRecord, Payslip, Poll, ShiftOverride, WorkSchedule,
)
from app.services import attendance as att
from app.services import leave as leave_service
from app.services import bank_advice, employer_banks
from app.services import payroll as engine
from app.services.entity import processing_entity

MONTHS = [calendar.month_name[i] for i in range(1, 13)]
MAX_CELLS = 1_000_000
PAYROLL = {"payroll"}


class ReportError(Exception):
    pass


@dataclass
class Result:
    title: str
    columns: list[str]
    rows: list[list[str]]
    subtitle: str = ""
    note: str = ""
    supported: bool = True
    # Row index -> a full-width line shown above that row (for example one block per employee).
    headers: dict[int, str] = field(default_factory=dict)
    # A band of group titles above the column headings: [("Basic Data", 4), ("Allowances", 2), ...]; the spans add up to len(columns).
    spans: list[tuple[str, int]] = field(default_factory=list)
    # A chart drawn above the table: {"type": "line" | "bar", "labels": [...], "series": [{"name": "Sick Leave", "values": [1, 0, ...]}], "title": ""}.
    chart: dict | None = None
    # One page per entry (a payslip, a tax certificate ...); see docs/06-logics/reports.md for the section types. When present the viewer shows these instead of the table.
    documents: list[dict] = field(default_factory=list)
    # Lines printed under the table ("Prepared By: ______").
    footer: list[str] = field(default_factory=list)
    # The Excel download in a layout of its own (FlowHCM's workbook differs from its screen): {"columns": [...], "rows": [[...]], "total": [...], "widths": [...]}. Values keep their type.
    # None means the Excel button downloads the table as it is shown.
    export: dict | None = None
    # The name of the downloaded workbook when it differs from the title (Salary Advice downloads as NetPayables, as in FlowHCM).
    file_name: str = ""
    # The report is a sheet the bank uploads: its Excel button downloads the CSV file (`/reports/<id>/csv`), columns and values as they are.
    csv: bool = False


@dataclass
class Ctx:
    db: Session
    employees: list[Employee]
    p: dict[str, str]
    extras: set[str] = field(default_factory=set)
    toggles: dict[str, bool] = field(default_factory=dict)
    today: date = field(default_factory=date.today)

    def get(self, key: str, default: str = "") -> str:
        value = self.p.get(key, default).strip()
        return "" if value in ("--ALL--", "ALL", "All", "Select One") else value

    def chosen(self, key: str) -> set[str]:
        """The values picked in a multi-select filter ("A|B"); empty means --ALL--."""
        return {item.strip() for item in self.get(key).split("|") if item.strip() not in ("", "--ALL--", "ALL")}

    def on(self, key: str) -> bool:
        return self.toggles.get(key, False)

    def day(self, key: str) -> date | None:
        return leave_service.parse_day(self.p.get(key))

    def period(self) -> tuple[date, date]:
        """The date range of the form: From/To Date, Month+Year pairs, a single Month+Year, or the current month."""
        start, end = self.day("from_date") or self.day("payslip_period_start_date"), self.day("to_date") or self.day("payslip_period_end_date")
        if start and end:
            if end < start:
                raise ReportError("To Date cannot be before From Date.")
            if self.get("duration") == "Till Yesterday" and end >= self.today:  # the Duration filter: today's day is not over yet
                end = self.today - timedelta(days=1)  # a range that starts today ends before it starts: empty
            return start, end
        for first_m, first_y, last_m, last_y in (("month_from", "year_from", "month_to", "year_to"), ("from_month", "from_year", "to_month", "to_year")):
            if self.p.get(first_m) and self.p.get(first_y):
                a, b = _ym(self.p.get(first_y), self.p.get(first_m)), _ym(self.p.get(last_y) or self.p.get(first_y), self.p.get(last_m) or self.p.get(first_m))
                if b < a:
                    raise ReportError("The last month cannot be before the first month.")
                return date(a[0], a[1], 1), date(b[0], b[1], calendar.monthrange(*b)[1])
        month_key = "month" if self.p.get("month") else "payslip_month"
        if self.p.get(month_key) and self.p.get("year"):
            y, m = _ym(self.p["year"], self.p[month_key])
            return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
        if self.p.get("year"):
            y = int(self.p["year"])
            return date(y, 1, 1), date(y, 12, 31)
        return date(self.today.year, self.today.month, 1), date(self.today.year, self.today.month, calendar.monthrange(self.today.year, self.today.month)[1])

    def months(self) -> list[tuple[int, int]]:
        start, end = self.period()
        out, y, m = [], start.year, start.month
        while (y, m) <= (end.year, end.month) and len(out) < 36:
            out.append((y, m))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return out


def _ym(year: str | None, month: str | None) -> tuple[int, int]:
    name = (month or "").strip()
    try:
        number = MONTHS.index(name) + 1 if name in MONTHS else int(name or 1)
        found = int(year or date.today().year)
    except ValueError:
        raise ReportError("Choose a valid month and year.") from None
    if not 1 <= number <= 12 or not 1900 <= found <= 2200:
        raise ReportError("Choose a valid month and year.")
    return found, number


def fmt(day: date | None) -> str:
    return day.strftime("%d-%b-%Y") if day else "--"


def num(value: Any) -> str:
    if value in (None, ""):
        return "0.00"
    return f"{Decimal(str(value)):,.2f}"


def dept(e: Employee) -> str:
    return e.department.name if e.department else ""


BASE = ["E.Code", "Name", "Station", "Department", "Group", "Designation"]


def base(e: Employee) -> list[str]:
    return [e.code, e.name, e.station, dept(e), e.employee_group, e.designation]


def numbered(rows: Iterable[list[str]]) -> list[list[str]]:
    return [[str(i), *row] for i, row in enumerate(rows, start=1)]


def sort_rows(ctx: Ctx, employees: list[Employee]) -> list[Employee]:
    if ctx.on("sort_by_employee_code"):
        return sorted(employees, key=lambda e: e.code)
    if ctx.on("sort_by_department"):
        return sorted(employees, key=lambda e: (dept(e), e.name))
    if ctx.on("sort_by_sub_department"):
        return sorted(employees, key=lambda e: (e.sub_department, e.name))
    return employees


REGISTRY: dict[str, Callable[[Ctx], Result]] = {}
NO_DATA = {
    "breakDetails": "Break punches are not recorded.", "breakLogs": "Break punches are not recorded.",
    "locationDetail": "Attendance has no GPS location in this application.", "locationWiseActivityReport": "Attendance has no GPS location in this application.",
    "machineLogReport": "There is no biometric device feed.", "SandwichDeductionReport": "Sandwich days are not calculated yet.",
    "attendancedetailswift": "The Swift export layout needs device data this application does not store.",
    "socialsecurityreport": "Social security registration data is not stored.", "shortTimededReport": "Short time adjustments are not calculated yet.",
    "PayrollComparisonCostCenterWiseReport": "Cost centers are not part of the employee salary.", "chequePrint": "Cheque printing needs bank cheque books, which are not stored.",
    "taxcertificate": "Tax certificates need the CPR deposit records matched to payslips.", "manualovertimeanalysis": "Manual overtime analysis needs overtime slabs, which are not applied yet.",
    "overtimepayoutreport": "Overtime slabs are not applied yet.",
}


def report(*ids: str):
    def wrap(fn: Callable[[Ctx], Result]) -> Callable[[Ctx], Result]:
        for rid in ids:
            REGISTRY[rid] = fn
        return fn
    return wrap


# Reports that list people (not payslips) and so have no payslip to carry the Payroll Setup: the setup chosen on the form keeps the people whose Salary Setup is exactly that setup
# ("Inoviotech Pvt Ltd" never brings in "PSEB Inoviotech Pvt Ltd").
SETUP_BY_SALARY = {"dailywagesbyattendance", "dailywagessummary", "salarychange", "IncrementDecrementReport", "salaryhistoryreport", "penaltyreport"}


def run(report_id: str, ctx: Ctx) -> Result:
    provider = REGISTRY.get(report_id)
    if provider is None:
        return Result(title=report_id, columns=[], rows=[], supported=False, note=NO_DATA.get(report_id, "This report has no data source in this application yet."))
    setup = ctx.chosen("payroll_setup")
    if setup and report_id in SETUP_BY_SALARY:
        chosen = {row.employee_id for row in ctx.db.scalars(select(EmployeeSalary).where(EmployeeSalary.payroll_setup.in_(setup)))}
        ctx.employees = [e for e in ctx.employees if e.id in chosen]
    try:
        result = provider(ctx)
    except att.RangeTooLarge as problem:
        raise ReportError(str(problem)) from None
    if len(result.rows) * max(1, len(result.columns)) > MAX_CELLS:
        raise ReportError("The report is too large. Narrow the filters or the date range.")
    return result


# ---- shared data access ---------------------------------------------------------------------------------------------


def request_rows(ctx: Ctx, screen: str, date_keys: tuple[str, ...] = ("Date",), employees_only: bool = True) -> list[tuple[ListRecord, dict[str, Any], dict[str, Any], Employee | None]]:
    by_id = {str(e.id): e for e in ctx.employees}
    start, end = ctx.day("from_date"), ctx.day("to_date")
    status = ctx.get("status")
    out = []
    for row in ctx.db.scalars(select(ListRecord).where(ListRecord.screen == f"req:{screen}", ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        employee = by_id.get(str(data.get("employeeId")))
        if employees_only and employee is None:
            continue
        values = data.get("values") or {}
        if status and row.status != status:
            continue
        stamp = next((leave_service.parse_day(str(values.get(k))) for k in date_keys if values.get(k)), None)
        if start and end and stamp and not start <= stamp <= end:
            continue
        out.append((row, data, values, employee))
    return out


def records(db: Session, screen: str) -> list[ListRecord]:
    return list(db.scalars(select(ListRecord).where(ListRecord.screen == screen, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)))


def profile(e: Employee, key: str) -> str:
    value = (e.profile or {}).get(key, "")
    return value if isinstance(value, str) else ""


def day_rows(ctx: Ctx) -> list[tuple[Employee, date, att.Plan | None, AttendanceDay | None, att.DayResult]]:
    start, end = ctx.period()
    if (end - start).days >= att.MAX_DAYS:
        raise ReportError(f"Choose at most {att.MAX_DAYS} days.")
    employees = ctx.employees
    if len(employees) * ((end - start).days + 1) > 50_000:
        raise ReportError("Too many employees for this date range. Narrow the filters.")
    ids = [e.id for e in employees]
    table, holidays = att.shifts(ctx.db), leave_service.holidays(ctx.db)
    plans, punched, taken = att.plan(ctx.db, ids, start, end), att.punches(ctx.db, ids, start, end), att.leaves(ctx.db, ids, start, end)
    out = []
    for e in employees:
        # A person is listed only for the days they worked here: nothing before the joining date, and for someone inactive nothing after the leaving date.
        joined = leave_service.parse_day(e.joining_date)
        left = leave_service.parse_day(str((e.profile or {}).get("LeavingDate") or "")) if e.account_status != "Active" else None
        for day in att.days_between(start, end):
            if (joined and day < joined) or (left and day > left):
                continue
            plan = plans.get((e.id, day))
            result = att.evaluate(day, plan, punched.get((e.id, day)), holidays, taken.get((e.id, day)), table, ctx.today, e.station)
            out.append((e, day, plan, punched.get((e.id, day)), result))
    return out


def _hours(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}" if minutes else "00:00"


# ---- HR reports -----------------------------------------------------------------------------------------------------


def _shown(value: str | None) -> str:
    """A stored day as dd-Mon-yyyy; anything else as it is."""
    day = leave_service.parse_day(value)
    return fmt(day) if day else (value or "")


def _within(value: str | None, low: date | None, high: date | None) -> bool:
    if not low and not high:
        return True
    day = leave_service.parse_day(value)
    return bool(day) and (not low or day >= low) and (not high or day <= high)


def _age(e: Employee) -> str:
    born = leave_service.parse_day(e.birthday)
    return str((date.today() - born).days // 365) if born else ""


def _service(e: Employee) -> str:
    joined = leave_service.parse_day(e.joining_date)
    if not joined:
        return ""
    left = leave_service.parse_day(profile(e, "LeavingDate")) if e.account_status != "Active" else None
    days = ((left or date.today()) - joined).days
    return f"{days // 365}y {days % 365 // 30}m"


@report("employeelistreport")
def employee_list(ctx: Ctx) -> Result:
    # (filter prefix, value of the employee)
    windows = {
        "joining_date": lambda e: e.joining_date, "confirmation_date": lambda e: profile(e, "ConfirmationDate"), "leaving_date": lambda e: profile(e, "LeavingDate"),
        "resign_date": lambda e: profile(e, "ResignDate"), "contract_start_date": lambda e: profile(e, "ContractStartDate"), "contract_end_date": lambda e: profile(e, "ContractEndDate"),
        "employee_creation_date": lambda e: e.created_at.date().isoformat() if e.created_at else "",
    }
    equals = {"gender": lambda e: profile(e, "Gender"), "designation": lambda e: e.designation, "cost_center": lambda e: profile(e, "CostCenter"), "region": lambda e: profile(e, "Region")}

    def keep(e: Employee) -> bool:
        if any(ctx.chosen(key) and get(e) not in ctx.chosen(key) for key, get in equals.items()):
            return False
        return all(_within(get(e), ctx.day(f"{key}_from"), ctx.day(f"{key}_to")) for key, get in windows.items())

    wanted = [e for e in sort_rows(ctx, ctx.employees) if keep(e)]
    columns = ["Code", "Name", "Father Name", "Designation", "Department", "Status", "Active/InActive", "Joining Date", "Station", "Group"]
    stored = lambda key: (lambda e: profile(e, key))
    dated = lambda key: (lambda e: _shown(profile(e, key)))
    optional = {
        "Date of Birth": lambda e: _shown(e.birthday), "Employee Age": _age, "Years of Service": _service, "Punch Code": lambda e: e.punch, "CNIC": lambda e: e.cnic, "Email/Username": lambda e: e.username,
        "Gender": stored("Gender"), "City": lambda e: e.city, "Country": lambda e: e.country, "Mobile No": stored("MobileNo"), "Reports To": lambda e: e.reports_to, "Role Template": lambda e: e.role_name,
        "Emirates ID": lambda e: e.emirates_id, "Nationality": stored("Nationality"), "Cost Center": stored("CostCenter"), "Region": stored("Region"),
        "Creation Date": lambda e: fmt(e.created_at.date()) if e.created_at else "", "Leave Date": dated("LeavingDate"), "Resign Date": dated("ResignDate"), "Leaving Reason": stored("LeavingReason"),
        "Confirmation Date": dated("ConfirmationDate"), "Cnic Expiry Date": dated("CnicExpiryDate"), "Cnic Issuance Date": dated("CnicIssuanceDate"),
        "Family Code:": stored("FamilyCode"), "EOBI Reg No:": stored("EobiRegistrationNo"), "EOBI Entry Date:": dated("EobiEntryDate"), "Social Security No.:": stored("SocialSecurityNo"),
        "Contract Duration": lambda e: " to ".join(part for part in (_shown(profile(e, "ContractStartDate")), _shown(profile(e, "ContractEndDate"))) if part),
        "Passport Expiry Date": dated("PassportExpiryDate"), "Passport Issuance Date": dated("PassportIssuanceDate"), "Visa Issuance Date": dated("VisaIssuanceDate"),
        "NTN Number": stored("NTNNo"), "Emirates ID Issuance Date": dated("EmiratesIDIssuanceDate"), "Emirates ID Expiry Date": dated("EmiratesIDExpiryDate"),
        "Insurance Title": stored("InsuranceTitle"), "Health Insurance Number": stored("HealthInsurancePolicyNumber"),
        "Health Insurance Issuance Date": dated("HealthInsurancePolicyIssuanceDate"), "Health Insurance Expiry Date": dated("HealthInsurancePolicyExpiryDate"),
    }
    chosen = [name for name in optional if name in ctx.extras]
    rows = [[e.code, e.name, profile(e, "FatherName"), e.designation, dept(e), e.employment_status, e.account_status, _shown(e.joining_date), e.station, e.employee_group, *[optional[n](e) for n in chosen]] for e in wanted]
    return Result("Employee List Report", ["S#", *columns, *chosen], numbered(rows))


@report("employeedepartment")
def employee_department(ctx: Ctx) -> Result:
    rows = [[e.code, e.name, dept(e), e.sub_department, e.station, e.employee_group] for e in sort_rows(ctx, ctx.employees)]
    return Result("Employee Department", ["S#", "Employee Code", "Employee Name", "Department", "Sub Department", "Station", "Group"], numbered(rows))


@report("departmentheadercount")
def department_headcount(ctx: Ctx) -> Result:
    start, end = ctx.period()
    days = att.days_between(start, min(end, date.fromordinal(start.toordinal() + 30)))
    groups: dict[str, list[Employee]] = defaultdict(list)
    for e in ctx.employees:
        groups[dept(e) or "--"].append(e)
    rows = []
    for name, members in sorted(groups.items()):
        counts = []
        for day in days:
            counts.append(str(sum(1 for e in members if (leave_service.parse_day(e.joining_date) or date.min) <= day)))
        rows.append([name, *counts])
    return Result("Department Header Count", ["S#", "Department Name", *[d.strftime("%d/%b/%Y (%A)") for d in days]], numbered(rows))


@report("employeelocation")
def employee_location(ctx: Ctx) -> Result:
    rows = [[str(c[0]), str(c[1]), str(c[2]), "--", f"{c[3]} m"] for r in records(ctx.db, "ipRestriction") if (c := [*r.cells, "", "", "", ""])]
    return Result("Employee Location", ["S#", "Area Name", "Latitude", "Longitude", "Mobile Id", "Distance"], [[str(i), *r] for i, r in enumerate(rows, 1)])


@report("employeematrices")
def employee_matrix(ctx: Ctx) -> Result:
    exits = {str(r.cells[0].get("employeeId")): leave_service.parse_day(str((r.cells[0].get("values") or {}).get("LeavingDate"))) for r in records(ctx.db, "req:employee-exit") if r.cells and isinstance(r.cells[0], dict)}
    years = sorted({(leave_service.parse_day(e.joining_date) or ctx.today).year for e in ctx.employees} | {ctx.today.year})
    rows = []
    total = 0
    for year in years:
        joined = sum(1 for e in ctx.employees if (leave_service.parse_day(e.joining_date) or ctx.today).year == year)
        left = sum(1 for e in ctx.employees if (exits.get(str(e.id)) or date.max).year == year)
        previous, total = total, total + joined - left
        rows.append([str(year), str(previous), str(joined), str(total), str(left), f"{(left / total * 100 if total else 0):.2f}%"])
    return Result("Employee Matrix", ["S#", "Year", "Previous Employee", "New Joinings", "Total Employees", "Employee Exits", "Turnover Rate"], numbered(rows))


def _leaving_dates(ctx: Ctx, employees: list[Employee]) -> dict[int, date]:
    """Leaving date per employee: the approved Employee Exit request, else the imported LeavingDate."""
    wanted = {str(e.id): e for e in employees}
    out: dict[int, date] = {}
    for row in records(ctx.db, "req:employee-exit"):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        e = wanted.get(str(data.get("employeeId")))
        day = leave_service.parse_day(str((data.get("values") or {}).get("LeavingDate") or ""))
        if e and day and row.status in ("Approved", "Forcefully Approved"):
            out[e.id] = day
    for e in employees:
        if e.id not in out and (day := leave_service.parse_day(profile(e, "LeavingDate"))):
            out[e.id] = day
    return out


def _all_status_employees(ctx: Ctx) -> list[Employee]:
    """The employees matching the organisation filters of the form, whether active or not (leavers belong in statistics)."""
    from app.api.v1.endpoints.attendance import OrgFilter

    allowed = ("country", "province", "city", "area", "vendor", "station", "department", "sub_department", "division", "grade")
    values = {key: ctx.p[key] for key in allowed if key in ctx.p}
    return OrgFilter(**values, status=ctx.p.get("employee_status", ctx.p.get("status", "")), inactive=True).employees(ctx.db)


@report("employeeStatistics")
def employee_statistics(ctx: Ctx) -> Result:
    """Headcount movement per station and year (or month): FirstDay Count is the net change on the first day of the
    period, LastDay Count the net change over the period (joinings minus exits), Avg Count their average and Left Count
    the exits. Every station is listed, with zeros where nothing happened, newest period first."""
    employees = _all_status_employees(ctx)
    this_year = ctx.today.year
    first_year = int(ctx.get("from_year") or this_year)
    last_year = int(ctx.get("to_year") or first_year)
    if last_year < first_year:
        first_year, last_year = last_year, first_year
    if last_year - first_year > 20:
        raise ReportError("Choose at most 21 years.")
    monthly = ctx.on("show_statistics_monthly")
    periods: list[tuple[str, date, date]] = []
    for year in range(last_year, first_year - 1, -1):
        if monthly:
            for month in range(12, 0, -1):
                periods.append((f"{calendar.month_abbr[month]}-{year}", date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])))
        else:
            periods.append((str(year), date(year, 1, 1), date(year, 12, 31)))
    leaving = _leaving_dates(ctx, employees)
    joined = {e.id: leave_service.parse_day(e.joining_date) for e in employees}
    by_station: dict[str, list[Employee]] = defaultdict(list)
    for e in employees:
        by_station[e.station or "--"].append(e)
    rows: list[list[str]] = []
    headers: dict[int, str] = {}
    for station in sorted(by_station):
        if ctx.on("show_grouping_station_wise"):
            headers[len(rows)] = f"Station : {station}"
        members = by_station[station]
        for label, start, end in periods:
            first = sum(1 for e in members if joined[e.id] == start) - sum(1 for e in members if leaving.get(e.id) == start)
            joins = sum(1 for e in members if joined[e.id] and start <= joined[e.id] <= end)
            left = sum(1 for e in members if leaving.get(e.id) and start <= leaving[e.id] <= end)
            last = joins - left
            rows.append([label, station, str(first), str(last), f"{(first + last) / 2:.2f}", str(left)])
    note = "Exits are counted from approved Employee Exit requests and imported leaving dates; an inactive employee with neither is not counted."
    return Result("Employee Statistics", ["S#", "Duration", "Station", "FirstDay Count", "LastDay Count", "Avg Count", "Left Count"], numbered(rows), subtitle=f"Employee Statistics {first_year} To {last_year}", note=note, headers=headers)


@report("employeeutilization")
def employee_utilization(ctx: Ctx) -> Result:
    from app.models import User

    users = {u.employee_id for u in ctx.db.scalars(select(User)) if u.employee_id and u.is_active}
    groups: dict[str, list[Employee]] = defaultdict(list)
    for e in ctx.employees:
        groups[dept(e) or "--"].append(e)
    rows = []
    for name, members in sorted(groups.items()):
        using = sum(1 for e in members if e.id in users)
        rows.append([name, str(using), str(len(members) - using), str(len(members)), f"{using / len(members) * 100:.2f}%"])
    return Result("Employee Utilization", ["S#", "Department", "USING", "NOT USING", "Grand Total", "Utilization"], numbered(rows))


@report("employeeacademics")
def employee_academics(ctx: Ctx) -> Result:
    rows = []
    for e in sort_rows(ctx, ctx.employees):
        for item in (e.profile or {}).get("_education") or []:
            if isinstance(item, dict):
                rows.append([e.code, e.name, item.get("institute", ""), item.get("qualification", ""), item.get("field", ""), item.get("grade", ""), item.get("from", ""), item.get("to", ""), item.get("place", "")])
    return Result("Employee Academics Report", ["S#", "Employee Code", "Employee Name", "Institute/University", "Qualification Type", "Field Of Study", "Grade", "From", "To", "Place"], numbered(rows))


@report("EmployeeAssetReport")
def employee_assets(ctx: Ctx) -> Result:
    possession, category = ctx.get("asset_issuance_type"), ctx.get("asset_type")
    rows = []
    for e in sort_rows(ctx, ctx.employees):
        for item in (e.profile or {}).get("_assets") or []:
            if isinstance(item, dict) and (not category or item.get("type") == category) and (not possession or item.get("inPossession") == ("Yes" if possession.lower().startswith("in") else "No")):
                rows.append([e.station, dept(e), e.employee_group, e.designation, item.get("refNo", ""), item.get("serialNo", ""), item.get("title", ""), item.get("category", ""), item.get("type", ""), item.get("inPossession", ""), item.get("checkIn", ""), item.get("checkOut", "")])
    return Result("Employee Asset Report", ["S#", "Station", "Department", "Group", "Designation", "RefNo", "SerialNo", "Title", "Asset Category", "Asset Type", "In Possession", "CheckInDate", "CheckOutDate"], numbered(rows))


@report("employeedocument")
def employee_documents(ctx: Ctx) -> Result:
    kind = ctx.get("document_type")
    rows = []
    for e in sort_rows(ctx, ctx.employees):
        for item in (e.profile or {}).get("_documents") or []:
            if isinstance(item, dict) and (not kind or item.get("type") == kind):
                rows.append([e.name, e.station, dept(e), e.designation, e.joining_date, item.get("title", ""), item.get("type", ""), item.get("uploadedBy", ""), item.get("uploadedOn", "")])
    return Result("Employee Document", ["S#", "Employee Name", "Station", "Department", "Designation", "Joining Date", "Title", "Document Type", "Uploaded By", "Uploaded On"], numbered(rows))


@report("employeedependantreport")
def employee_dependants(ctx: Ctx) -> Result:
    rows = []
    for e in sort_rows(ctx, ctx.employees):
        for r in records(ctx.db, f"employee-dependants-{e.id}"):
            c = [*r.cells, *[""] * 8]
            rows.append([e.station, dept(e), e.employee_group, e.designation, str(c[0]), str(c[1]), str(c[2]), str(c[5]), str(c[3]), str(c[6])])
    return Result("Employee Dependant", ["S#", "Station", "Department", "Group", "Designation", "RefNo", "Dependant", "Relation", "Marital Status", "CNIC", "Nominee"], numbered(rows))


# "Additional Report Fields" tick boxes -> the change types they switch on.
HISTORY_EXTRAS = {
    "Employee OnBoard": ["Employee OnBoard"], "Change In Department": ["Change in Employee Department"], "Change In Sub Department": ["Change in Employee Subdepartment"],
    "Change In Designation": ["Change in Employee Designation"], "Change In Country": ["Change in Employee Country"], "ChangeInProvince": ["Change in Employee Province"],
    "Change In City": ["Change in Employee City"], "Change In Area": ["Change in Employee Area"], "Change In Station": ["Change in Station"],
    "Change In Division": ["Change in Employee Division"], "Change In Vendor": ["Change in Employee Vendor"], "Change In Employee Reports To": ["Change in Employee Reports To"],
    "Change In Salary": ["Change in Salary"], "Change In Group": ["Change in Employee Group"], "Change In Employee Status": ["Change in Employee Status"],
    "Change In Status": ["Change in Status"], "Blacklisted Employee": ["Blacklisted Employee"], "Whitelisted Employee": ["Whitelisted Employee"],
    "Change In Employee Code": ["Change in Employee Code"], "Change In Punch Code": ["Change in Employee Punch Code"], "Change In Address": ["Change in Employee Address"],
    "Change In Account No": ["Change in Employee Account No"], "Change In Mobile No": ["Change in Employee MobileNo"], "Change In Employee Grade": ["Change in Employee Grade"],
}


def _confirmation(e: Employee) -> str:
    day = leave_service.parse_day(profile(e, "ConfirmationDate"))
    return day.strftime("%d/%B/%Y") if day else "--"


@report("employeehistory")
def employee_history(ctx: Ctx) -> Result:
    """Every recorded change of the chosen employees, one block per employee with the profile line the reference
    report prints, then the changes (date, type, from, to) numbered continuously. Changes are recorded from the
    moment an employee, status flag or salary is saved here; nothing earlier exists to report."""
    start, end = ctx.day("from_date"), ctx.day("to_date")
    wanted_types = {t for label in ctx.extras for t in HISTORY_EXTRAS.get(label, [])}
    by_id = {str(e.id): e for e in ctx.employees}
    chosen, designation = ctx.chosen("employee"), ctx.chosen("designation")
    changes: dict[int, list[tuple[datetime, str, str, str]]] = defaultdict(list)
    for log in ctx.db.scalars(select(AuditLog).where(AuditLog.resource == "employee").order_by(AuditLog.id)):
        e = by_id.get(log.resource_id)
        stamp = log.created_at
        if e is None or (start and stamp.date() < start) or (end and stamp.date() > end):
            continue
        for item in (log.detail or {}).get("changes") or []:
            if isinstance(item, dict) and (not wanted_types or item.get("type") in wanted_types):
                changes[e.id].append((stamp, str(item.get("type", "")), str(item.get("from", "--")), str(item.get("to", "--"))))
    rows: list[list[str]] = []
    headers: dict[int, str] = {}
    for e in sort_rows(ctx, ctx.employees):
        if not changes.get(e.id) or (chosen and not chosen & {e.name, e.code, f"{e.name} ({e.code})", f"({e.code}) {e.name}"}) or (designation and e.designation not in designation):
            continue
        headers[len(rows)] = (
            f"Employee : ({e.code}) {e.name} | Department : {dept(e)} Department | CNIC/Emirates : {e.cnic or '--'} | Confirmation Date : {_confirmation(e)} | "
            f"Station : {e.station or '--'} | Status : {e.employment_status} | Email : {e.username or '--'} | Designation : {e.designation or '--'} | "
            f"Group : {e.employee_group or '--'} | Joining Date : {e.joining_date or '--'}"
        )
        for stamp, kind, old, new in sorted(changes[e.id], key=lambda c: c[0]):
            rows.append([stamp.strftime("%d-%B-%Y %I:%M:%S %p"), kind, old, new])
    subtitle = f"From {start.strftime('%d/%b/%Y') if start else '--'} To {end.strftime('%d/%b/%Y') if end else '--'}"
    return Result("Employee History Report", ["S#", "Date", "Change Type", "From", "To"], numbered(rows), subtitle=subtitle, headers=headers)


@report("employeerolereport")
def employee_roles(ctx: Ctx) -> Result:
    rows = [[e.name, f"{e.code} / {dept(e)}", e.role_name, "Yes" if e.web_attendance else "No", "Yes" if e.manual_attendance else "No"] for e in sort_rows(ctx, ctx.employees)]
    return Result("Employee Role Report", ["S#", "Employee Name", "Detail", "Role Template Name", "Web Attendance", "Mobile Attendance"], numbered(rows))


@report("resignationdetail")
def resignation_detail(ctx: Ctx) -> Result:
    rows = []
    reason = ctx.get("resign_reason")
    for row, data, v, e in request_rows(ctx, "employee-resignation", ("ResignationDate",)):
        if reason and v.get("ResignReason") != reason:
            continue
        rows.append([e.code, e.name, e.employment_status, e.station, dept(e), e.sub_department, e.employee_group, e.designation, v.get("ResignationDate", ""), v.get("LastWorkingDate", ""), v.get("ResignReason", ""), row.status])  # type: ignore[union-attr]
    return Result("Resignation Detail", ["S#", "Code", "Name", "Employee Status", "Station", "Department", "Sub Department", "Employee Group", "Designation", "Resignation Date", "Last Working Date", "Resign Reason", "Status"], numbered(rows))


@report("resignationsummary")
def resignation_summary(ctx: Ctx) -> Result:
    counter: dict[str, Counter] = defaultdict(Counter)
    for row, data, v, e in request_rows(ctx, "employee-resignation", ("ResignationDate",)):
        counter[dept(e) or "--"][str(v.get("ResignReason") or "Other")] += 1  # type: ignore[arg-type]
    rows = [[name, str(sum(c.values())), str(c.get("Voluntary", 0)), str(c.get("Involuntary", 0)), str(sum(c.values()) - c.get("Voluntary", 0) - c.get("Involuntary", 0))] for name, c in sorted(counter.items())]
    return Result("Resignation Summary", ["S#", "Department", "Total Resignations", "Voluntarily", "Involuntarily", "Other"], numbered(rows))


@report("employeetrasnferreport")
def employee_transfers(ctx: Ctx) -> Result:
    rows = []
    for row, data, v, e in request_rows(ctx, "employee-transfer", ("TransferDate",)):
        rows.append([e.code, e.name, v.get("TransferDate", ""), v.get("Type", ""), v.get("Station", ""), v.get("Department", ""), v.get("SubDepartment", ""), v.get("EmployeeReportsTo", ""), row.status])  # type: ignore[union-attr]
    return Result("Employee Transfer", ["S#", "Emp Code", "Emp Name", "Transfer Date", "Type", "Station", "Department", "Sub Department", "Reports To", "Status"], numbered(rows))


@report("suggestion")
def suggestions(ctx: Ctx) -> Result:
    rows = [[d.get("employee", ""), v.get("Title", ""), v.get("Category", ""), r.status, d.get("addedOn", "")] for r in records(ctx.db, "req:suggestions") if (d := r.cells[0] if r.cells and isinstance(r.cells[0], dict) else {}) and (v := d.get("values") or {})]
    return Result("Suggestion Report", ["S#", "Employee", "Title", "Category", "Status", "Added On"], numbered(rows))


@report("pollreport")
def polls(ctx: Ctx) -> Result:
    wanted = ctx.get("poll")
    rows = [[p.title, p.status, p.ends_on, ", ".join(str(o) for o in (p.options or [])), p.added_by] for p in ctx.db.scalars(select(Poll).order_by(Poll.id)) if not wanted or p.title == wanted]
    return Result("Poll Report", ["S#", "Title", "Status", "Ends On", "Options", "Added By"], numbered(rows))


# ---- Attendance reports ---------------------------------------------------------------------------------------------


def _attendance_table(ctx: Ctx, title: str, keep: Callable[[Any], bool], extra_cols: list[str], extra: Callable[[Any], list[str]]) -> Result:
    rows = []
    for e, day, plan, punch, res in day_rows(ctx):
        if keep((e, day, plan, punch, res)):
            rows.append([e.code, e.punch, e.name, plan.shift if plan and plan.shift else "", e.station, dept(e), e.employee_group, e.designation, fmt(day), *extra((e, day, plan, punch, res))])
    return Result(title, ["S#", "E.Code", "P.Code", "Name", "Shift", "Station", "Department", "Group", "Designation", "Date", *extra_cols], numbered(rows), subtitle=f"{fmt(ctx.period()[0])} to {fmt(ctx.period()[1])}")


def _punch_cols(item: Any) -> list[str]:
    _e, _day, _plan, punch, res = item
    return [res.schedule_in or "--", res.schedule_out or "--", punch.time_in if punch and punch.time_in else "--", punch.time_out if punch and punch.time_out else "--", res.status]


@report("absentemployees")
def absent(ctx: Ctx) -> Result:
    return _attendance_table(ctx, "Absent Employees", lambda i: i[4].status == "Absent", ["Status"], lambda i: [i[4].status])


@report("latecomers")
def late(ctx: Ctx) -> Result:
    return _attendance_table(ctx, "Late Comers", lambda i: "Late" in i[4].flags, ["Schedule In", "Schedule Out", "In", "Out", "Status"], _punch_cols)


@report("earlyleavers")
def early_leavers(ctx: Ctx) -> Result:
    return _attendance_table(ctx, "Early Leavers", lambda i: "Early" in i[4].flags, ["Schedule In", "Schedule Out", "In", "Out", "Status"], _punch_cols)


@report("earlycomers")
def early_comers(ctx: Ctx) -> Result:
    def came_early(i: Any) -> bool:
        _e, _d, _p, punch, res = i
        return bool(punch and punch.time_in and res.schedule_in and att.valid_time(res.schedule_in) and att._minutes(punch.time_in) < att._minutes(res.schedule_in))
    return _attendance_table(ctx, "Early Comers", came_early, ["Schedule In", "Schedule Out", "In", "Out", "Status"], _punch_cols)


@report("CompanyMissingAtt")
def missing(ctx: Ctx) -> Result:
    return _attendance_table(ctx, "Missing Attendance", lambda i: i[4].status in ("Missing Attendance", "Missing Att On Holiday"), ["In", "Out", "Status"], lambda i: [i[3].time_in if i[3] and i[3].time_in else "--", i[3].time_out if i[3] and i[3].time_out else "--", i[4].status])


@report("manualreport", "manualLogReport")
def manual_entries(ctx: Ctx) -> Result:
    return _attendance_table(ctx, "Manual Entry Report", lambda i: bool(i[3] and i[3].source in ("amend", "upload", "request")), ["Schedule In", "Schedule Out", "In", "Out", "Entered By", "Source"],
                             lambda i: [i[4].schedule_in or "--", i[4].schedule_out or "--", i[3].time_in, i[3].time_out, i[3].modified_by, i[3].source])


@report("offdayreport")
def off_day_work(ctx: Ctx) -> Result:
    return _attendance_table(ctx, "Off Day Work Report", lambda i: i[4].status in ("Present On Holiday", "Missing Att On Holiday"), ["In", "Out", "Worked", "Status"],
                             lambda i: [i[3].time_in, i[3].time_out, _hours(i[4].worked), i[4].status])


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _clock_gap(start: str, end: str) -> int:
    """Minutes from one clock time to another, going over midnight when needed (-720 to 720 for a punch against its shift start)."""
    gap = (att._minutes(end) - att._minutes(start)) % 1440
    return gap - 1440 if gap > 720 else gap


@report("physicalattendencereport", "attendancedetail", "attendanceActivityLogs")
def attendance_detail(ctx: Ctx) -> Result:
    present_only = ctx.on("show_present_only")
    rows = []
    for e, day, plan, punch, res in day_rows(ctx):
        if present_only and not att.is_present(res.status):
            continue
        late = short = excess = 0
        if punch and res.schedule_in and att.valid_time(res.schedule_in) and res.status.startswith("Present") and "Holiday" not in res.status:
            planned = (att._minutes(res.schedule_out) - att._minutes(res.schedule_in)) % 1440 or 1440
            if punch.time_in and "Late" in res.flags:
                late = max(0, _clock_gap(res.schedule_in, punch.time_in))
            short = max(0, planned - res.worked) if res.worked else 0
            excess = max(0, res.worked - planned)
        before = after = 0
        if punch and res.schedule_in and res.schedule_out and att.valid_time(res.schedule_in) and att.valid_time(res.schedule_out):
            # Time worked outside the shift: before it starts and after it ends (the report's "OT Before Time" and "OT After Time").
            if punch.time_in and att.valid_time(punch.time_in):
                before = max(0, -_clock_gap(res.schedule_in, punch.time_in)) if res.status.startswith("Present") else 0
            if punch.time_out and att.valid_time(punch.time_out):
                after = max(0, _clock_gap(res.schedule_out, punch.time_out)) if res.status.startswith("Present") else 0
        overnight = bool(res.schedule_in and res.schedule_out and att.valid_time(res.schedule_in) and att.valid_time(res.schedule_out) and att._minutes(res.schedule_out) <= att._minutes(res.schedule_in))
        out_day = day + timedelta(days=1) if overnight else day
        profile = e.profile or {}
        rows.append([e.code, e.punch, e.name, e.account_status, e.reports_to, e.station, dept(e), e.sub_department, e.department.code if e.department and e.department.code else "--",
                     str(profile.get("CostCenterCode") or profile.get("CostCenter") or "--"), e.employment_status, e.grade or "--", e.employee_group, e.designation, e.vendor or "--",
                     plan.shift if plan and plan.shift else "", day.strftime("%A"), fmt(day), fmt(out_day), res.schedule_in or "--", res.schedule_out or "--",
                     fmt(punch.date_in) if punch and punch.time_in else "--", fmt(punch.date_out) if punch and punch.time_out else "--",
                     punch.time_in if punch and punch.time_in else "--", punch.time_out if punch and punch.time_out else "--", _clock(before), _clock(after), _hours(res.worked),
                     _clock(late), _clock(short), _clock(excess), "-", "-", "00:00", "00:00", res.status + (f" ({', '.join(res.flags)})" if res.flags else "")])
    if ctx.on("grouping_department_wise"):
        rows.sort(key=lambda r: (r[6], r[0]))
    return Result("Attendance Detail", ["S#", "Code", "Punch Code", "Employee", "Status", "Manager", "Station", "Department", "Sub Department", "Department Code", "Cost Center Code", "Employee Status", "Grade",
                                        "Group", "Designation", "Vendor", "Shift", "Day", "Date", "Schedule Date Out", "Schedule In", "Schedule Out", "Actual Date In", "Actual Date Out", "Actual In",
                                        "Actual Out", "OT Before Time", "OT After Time", "Worked", "Late Time", "Short Time", "Excess Time", "In Location", "Out Location", "Approved OverTime",
                                        "Calculated OverTime", "Remarks"], numbered(rows), subtitle=f"{fmt(ctx.period()[0])} to {fmt(ctx.period()[1])}")


@report("attendanceRegister", "attendanceRegisterDetail")
def attendance_register(ctx: Ctx) -> Result:
    start, end = ctx.period()
    days = att.days_between(start, end)
    codes = {"Present": "P", "Present On Holiday": "P(H)", "Absent": "A", "Holiday": "H", "Gazetted Holiday": "GH", "Leave": "L", "Half Day Leave": "HL", "Quarter Day Leave": "QL", "Missing Attendance": "M", "Missing Att On Holiday": "M"}
    grid: dict[int, dict[date, str]] = defaultdict(dict)
    for e, day, _p, _punch, res in day_rows(ctx):
        grid[e.id][day] = codes.get(res.status, "") + ("(L)" if "Late" in res.flags else "")
    rows = []
    for e in sort_rows(ctx, ctx.employees):
        cells = [grid[e.id].get(d, "") for d in days]
        rows.append([e.code, e.name, f"{dept(e)} / {e.designation}", *cells, str(sum(1 for c in cells if c.startswith(("P", "M"))))])
    return Result("Attendance Register Report", ["S#", "Code", "Name", "Details", *[d.strftime("%d-%b (%a)") for d in days], "Total Present"], numbered(rows))


@report("monthlyattendancesummary")
def attendance_summary(ctx: Ctx) -> Result:
    rows = []
    for year, month in ctx.months():
        for s in att.close_summary(ctx.db, sort_rows(ctx, ctx.employees), year, month, ctx.today):
            e = s.employee
            rows.append([e.code, e.name, dept(e), e.employee_group, e.designation, f"{MONTHS[month - 1]} {year}", str(s.total), str(s.scheduled), str(s.present), str(s.on_holiday), str(s.holidays + s.gazetted),
                         str(s.absent), str(s.missing), str(s.lwp), str(s.lwop), str(s.flags.get("Late", 0)), str(s.flags.get("Early", 0)), _hours(s.ot_weekday + s.ot_holiday + s.ot_gazetted)])
    return Result("Monthly Attendance Summary", ["S#", "Code", "Employee Name", "Department", "Group", "Designation", "Month", "Total Days", "Schedule Days", "Present", "Present On Holiday", "Holidays", "Absent",
                                                  "Missing", "Leave With Pay", "Leave Without Pay", "Late", "Early Out", "Overtime Hrs"], numbered(rows))


SUMMARY_COLUMNS = ["S#", "Code", "Status", "PunchCode", "EmployeeName", "Station", "Department", "DepartmentCode", "CostCenterCode", "EmployeeStatus", "Grade", "Group", "Designation", "Vendor",
                   "Total Days", "Schedule Days", "TotalHoliday", "TotalClub", "TotalSandwich", "Gazzeted Days", "Special Days", "TotalPresent", "Present On Holiday", "Present On Working Days",
                   "Present On Gazzeted", "Present On Special", "TotalAbsent", "TotalMissing", "TotalEarlyOut", "Total Late", "Total Short Day", "Total Absent For Short Time", "Total Half Day",
                   "TotalScheduledTime", "Total Worked Time", "TotalAbsentTime", "TotalShortTime", "TotalExcessTime", "TotalLateTime", "TotalShortExcess", "TotalBreakTime", "TotalLeaveAvail"]
SUMMARY_MAX_DAYS = 400
LEAVE_SHARE = {"Leave": 1.0, "Half Day Leave": 0.5, "Quarter Day Leave": 0.25}


def _clock_long(minutes: int) -> str:
    """Minutes as the original writes totals: hours can pass 99 (1665:00:00); a negative total keeps its sign."""
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    return f"{sign}{minutes // 60:02d}:{minutes % 60:02d}:00"


@report("attendancesummary")
def employee_attendance_summary(ctx: Ctx) -> Result:
    """One row per employee for the whole period: days by kind, present / absent / missing / late / early / short counts and the scheduled, worked, short, excess and late time."""
    start, end = ctx.period()
    if (end - start).days >= SUMMARY_MAX_DAYS:
        raise ReportError(f"Choose at most {SUMMARY_MAX_DAYS} days.")
    employees = sort_rows(ctx, ctx.employees)
    if len(employees) * ((end - start).days + 1) > 400_000:
        raise ReportError("Too many employees for this date range. Narrow the filters.")
    ids = [e.id for e in employees]
    table, holidays = att.shifts(ctx.db), leave_service.holidays(ctx.db)
    totals: dict[int, Counter] = {e.id: Counter() for e in employees}
    joined = {e.id: leave_service.parse_day(e.joining_date) for e in employees}
    chunk_start = start
    while chunk_start <= end:
        chunk_end = min(end, chunk_start + timedelta(days=30))
        plans, punched, taken = att.plan(ctx.db, ids, chunk_start, chunk_end), att.punches(ctx.db, ids, chunk_start, chunk_end), att.leaves(ctx.db, ids, chunk_start, chunk_end)
        for e in employees:
            t = totals[e.id]
            for day in att.days_between(chunk_start, chunk_end):
                if joined[e.id] and day < joined[e.id]:
                    continue
                punch = punched.get((e.id, day))
                res = att.evaluate(day, plans.get((e.id, day)), punch, holidays, taken.get((e.id, day)), table, ctx.today, e.station)
                if not res.status and not punch:
                    continue  # nothing is known about the day (not scheduled, no data)
                t["days"] += 1
                status = res.status
                worked_here = bool(punch and (punch.time_in or punch.time_out))
                planned = 0
                if res.schedule_in and res.schedule_out and att.valid_time(res.schedule_in) and att.valid_time(res.schedule_out):
                    planned = (att._minutes(res.schedule_out) - att._minutes(res.schedule_in)) % 1440 or 1440
                if status in ("Holiday", "Present On Holiday", "Missing Att On Holiday"):
                    t["holiday"] += 1
                    t["present_holiday"] += status == "Present On Holiday"
                elif status == "Gazetted Holiday":
                    t["gazetted"] += 1
                    t["present_gazetted"] += worked_here
                elif status == "Special Holiday":
                    t["special"] += 1
                    t["present_special"] += worked_here
                else:
                    t["schedule"] += 1
                    t["scheduled_minutes"] += planned
                    t["present_working"] += att.is_present(status) or status in ("Late", "Early")
                if status == "Absent":
                    t["absent"] += 1
                    t["absent_minutes"] += planned
                if status in ("Missing Attendance", "Missing Att On Holiday"):
                    t["missing"] += 1
                t["early"] += "Early" in res.flags
                t["late"] += "Late" in res.flags
                t["short_day"] += "Short Day" in res.flags or status == "Short Day"
                t["short_time_absent"] += "Absent For Short Time" in res.flags or status == "Absent For Short Time"
                t["half_day"] += "Half Day" in res.flags or status == "Half Day"
                t["leave"] += LEAVE_SHARE.get(status, 0)
                if worked_here:
                    t["worked"] += res.worked
                    if planned and status.startswith("Present") and "Holiday" not in status:
                        t["short"] += max(0, planned - res.worked) if res.worked else 0
                        t["excess"] += max(0, res.worked - planned)
                        if "Late" in res.flags and punch.time_in and res.schedule_in and att.valid_time(punch.time_in):
                            t["late_minutes"] += max(0, _clock_gap(res.schedule_in, punch.time_in))
        chunk_start = chunk_end + timedelta(days=1)
    rows = []
    for e in employees:
        t = totals[e.id]
        profile = e.profile or {}
        present = t["present_working"] + t["present_holiday"] + t["present_gazetted"] + t["present_special"]
        leave = t["leave"]
        rows.append([e.code, e.account_status, e.punch, e.name, e.station, dept(e), e.department.code if e.department and e.department.code else "--", str(profile.get("CostCenterCode") or profile.get("CostCenter") or "--"),
                     e.employment_status, e.grade or "--", e.employee_group, e.designation, e.vendor or "--",
                     str(t["days"]), str(t["schedule"]), str(t["holiday"]), "0", "0", str(t["gazetted"]), str(t["special"]), str(present), str(t["present_holiday"]), str(t["present_working"]),
                     str(t["present_gazetted"]), str(t["present_special"]), str(t["absent"]), str(t["missing"]), str(t["early"]), str(t["late"]), str(t["short_day"]), str(t["short_time_absent"]), str(t["half_day"]),
                     _clock_long(t["scheduled_minutes"]), _clock_long(t["worked"]), _clock_long(t["absent_minutes"]), _clock_long(t["short"]), _clock_long(t["excess"]), _clock_long(t["late_minutes"]),
                     _clock_long(t["excess"] - t["short"]), "00:00:00", str(int(leave) if leave == int(leave) else leave)])
    return Result("Attendance Summary", SUMMARY_COLUMNS, numbered(rows), subtitle=f"Dates From: {fmt(start)} to {fmt(end)}")


@report("attendanceAnalysisReport")
def attendance_analysis(ctx: Ctx) -> Result:
    totals: dict[int, Counter] = defaultdict(Counter)
    for e, _day, _plan, _punch, res in day_rows(ctx):
        t = totals[e.id]
        t["worked"] += res.worked
        t["late"] += "Late" in res.flags
        t["early"] += "Early" in res.flags
        t["ot"] += res.overtime
        t["present"] += att.is_present(res.status)
        t["absent"] += res.status == "Absent"
    rows = [[e.code, e.name, _hours(totals[e.id]["worked"]), str(totals[e.id]["late"]), str(totals[e.id]["early"]), _hours(totals[e.id]["ot"]), str(totals[e.id]["present"]), str(totals[e.id]["absent"])] for e in sort_rows(ctx, ctx.employees)]
    return Result("Attendance Analysis", ["S#", "Employee Code", "Employee Name", "Total Worked Time", "Total Late", "Total Early Out", "Overtime Hrs", "Present Days", "Absent Days"], numbered(rows))


@report("attendanceTurnoverreport")
def attendance_turnover(ctx: Ctx) -> Result:
    groups: dict[tuple[str, str], Counter] = defaultdict(Counter)
    day = ctx.day("date") or ctx.today
    ctx.p["from_date"] = ctx.p["to_date"] = day.isoformat()
    for e, _d, _plan, _punch, res in day_rows(ctx):
        c = groups[(dept(e), e.employee_group)]
        c["head"] += 1
        c["present"] += att.is_present(res.status)
        c["absent"] += res.status == "Absent"
        c["leave"] += res.status in ("Leave", "Half Day Leave", "Quarter Day Leave")
        c["holiday"] += res.status in ("Holiday", "Gazetted Holiday")
        c["late"] += "Late" in res.flags
    rows = [[d, g, str(c["present"]), str(c["absent"]), str(c["leave"]), str(c["holiday"]), str(c["head"]), f"{c['present'] / c['head'] * 100:.2f}%", str(c["present"] - c["late"])] for (d, g), c in sorted(groups.items())]
    return Result("Attendance Turnover", ["Department", "Employee Group", "Present", "Absent", "Leave", "Holiday", "HeadCount", "Present%", "On Time"], rows, subtitle=fmt(day))


@report("shiftreport")
def shift_report(ctx: Ctx) -> Result:
    start, end = ctx.period()
    days = att.days_between(start, end)
    plans = att.plan(ctx.db, [e.id for e in ctx.employees], start, end)
    rows = [[e.code, e.punch, e.name, e.station, dept(e), e.employee_group, e.designation, *[(plans.get((e.id, d)).shift or "--") if plans.get((e.id, d)) else "--" for d in days]] for e in sort_rows(ctx, ctx.employees)]
    return Result("Employee Shift Report", ["S#", "E.Code", "P.Code", "Name", "Station", "Department", "Group", "Designation", *[d.strftime("%d-%b (%a)") for d in days]], numbered(rows))


@report("shifthistoryreport", "irregularShiftReport")
def shift_history(ctx: Ctx) -> Result:
    start, end = ctx.period()
    ids = {e.id: e for e in ctx.employees}
    rows = []
    for o in ctx.db.scalars(select(ShiftOverride).where(ShiftOverride.day >= start, ShiftOverride.day <= end).order_by(ShiftOverride.day)):
        e = ids.get(o.employee_id)
        if e:
            default = att.plan(ctx.db, [e.id], o.day, o.day).get((e.id, o.day))
            rows.append([f"{e.code} {e.name}", fmt(o.day), "Shift Change", o.modified_by, default.default if default and default.default else "--", o.shift])
    return Result("Shift History Report", ["S#", "Employee", "Date", "Change Type", "Created By", "Previous Shift", "Current Shift"], numbered(rows))


@report("workschedule")
def work_schedule(ctx: Ctx) -> Result:
    start, end = ctx.period()
    ids = {e.id: e for e in ctx.employees}
    months = {(y, m) for y, m in ctx.months()}
    rows = []
    for w in ctx.db.scalars(select(WorkSchedule).order_by(WorkSchedule.year, WorkSchedule.month)):
        e = ids.get(w.employee_id or 0)
        if e and (w.year, w.month) in months:
            rows.append([e.code, e.punch, e.name, e.station, dept(e), e.employee_group, e.designation, str(w.year), MONTHS[w.month - 1], w.schedule_name])
    return Result("Work Schedule", ["S#", "E.Code", "P.Code", "Name", "Station", "Department", "Group", "Designation", "Year", "Month", "Schedule Name"], numbered(rows))


@report("attendanceRequest")
def attendance_requests(ctx: Ctx) -> Result:
    rows = []
    for row, data, v, e in request_rows(ctx, "attendance-request", ("AttendanceDate",)):
        rows.append([e.code, e.name, e.station, dept(e), e.employee_group, e.designation, v.get("AttendanceDate", ""), v.get("InTime", ""), v.get("OutTime", ""), v.get("AttendanceType", ""), v.get("Reason", ""), row.status, data.get("addedOn", "")])  # type: ignore[union-attr]
    return Result("Attendance Request", ["S#", "Emp Code", "Emp Name", "Station Name", "Department Name", "Emp Group", "Designation", "Attendance Date", "Correct In", "Correct Out", "Type", "Reason", "Status", "Added On"], numbered(rows))


@report("exemptionRequest")
def exemption_requests(ctx: Ctx) -> Result:
    rows = []
    for row, data, v, e in request_rows(ctx, "exemption-request", ("Date",)):
        rows.append([e.code, e.name, v.get("Date", ""), e.station, dept(e), e.employee_group, v.get("FlagType", ""), v.get("ExemptionType", ""), v.get("Reason", ""), row.status])  # type: ignore[union-attr]
    return Result("Exemption Request", ["S#", "Emp Code", "Emp Name", "Exemption Date", "Station Name", "Department Name", "Emp Group", "Flag Type", "Exemption Type", "Reason", "Status"], numbered(rows))


@report("worksheetdetail", "worksheetsummary")
def worksheets(ctx: Ctx) -> Result:
    rows = []
    for row, data, v, e in request_rows(ctx, "worksheet", ("Date",)):
        rows.append([e.code, e.name, dept(e), e.employee_group, e.station, e.designation, v.get("Project", ""), v.get("Title", ""), v.get("Date", ""), f"{v.get('StartTime', '')} - {v.get('EndTime', '')}", v.get("Description", ""), row.status])  # type: ignore[union-attr]
    return Result("WorkSheet Detail", ["S#", "E.Code", "Name", "Department", "Group", "Station", "Designation", "Project", "Title", "Date", "Time", "Description", "Status"], numbered(rows))


@report("consecutiveDaysReport")
def consecutive_days(ctx: Ctx) -> Result:
    minimum = int(ctx.get("min_consecutive_days") or 3)
    kind = ctx.get("flag_type") or "Absent"
    streaks: dict[int, tuple[int, date | None]] = {}
    rows = []
    for e, day, _plan, _punch, res in day_rows(ctx):
        hit = res.status == kind or kind in res.flags
        run, first = streaks.get(e.id, (0, None))
        run, first = (run + 1, first or day) if hit else (0, None)
        streaks[e.id] = (run, first)
        if hit and run == minimum:
            rows.append([e.code, e.name, dept(e), kind, fmt(first), ""])
        elif hit and run > minimum:
            rows[-1][5] = f"{run} days"
    return Result("Consecutive Days Report", ["S#", "Employee Code", "Employee Name", "Department", "Type", "From", "Days"], numbered(rows))


# ---- Leave reports --------------------------------------------------------------------------------------------------


@report("leaveQuota")
def leave_quota(ctx: Ctx) -> Result:
    kind, year = ctx.get("leave_type"), ctx.get("year")
    ids = {e.id: e for e in ctx.employees}
    rows = []
    for q in ctx.db.scalars(select(LeaveQuota).order_by(LeaveQuota.employee_name, LeaveQuota.leave_type)):
        e = ids.get(q.employee_id or 0)
        if not e or (kind and q.leave_type != kind) or (year and q.quota_start and str(q.quota_start.year) != year):
            continue
        rows.append([e.code, e.punch, e.name, e.station, dept(e), e.employee_group, e.designation, q.leave_type, fmt(q.quota_start), fmt(q.quota_end), num(q.allowed), num(q.carried_over), num(q.compensatory),
                     num(q.penalty), num(q.club_sandwich), num(q.taken), num(q.pending), num(q.remaining)])
    return Result("Leave Quota Report", ["S#", "E.Code", "P.Code", "Name", "Station", "Department", "Group", "Designation", "Leave Type", "Quota Start Date", "Quota End Date", "Leave Allowed", "Carried Over",
                                         "Compensatory", "Leave Penalty", "Club/Sandwich", "Leave Taken", "Leave Pending", "Remaining Leaves"], numbered(rows), subtitle=f"Year: {year}" if year else "")


@report("leaveBalance")
def leave_balance(ctx: Ctx) -> Result:
    ids = {e.id: e for e in ctx.employees}
    year = int(ctx.get("year") or ctx.today.year)
    month = _ym(str(year), ctx.get("month"))[1] if ctx.get("month") else 0
    kind = ctx.get("leave_type")
    rows, headers = [], []
    stmt = select(LeaveBalance).where(LeaveBalance.period_year == year).order_by(LeaveBalance.period_month, LeaveBalance.employee_name)
    for b in ctx.db.scalars(stmt.where(LeaveBalance.period_month == month) if month else stmt):
        e = ids.get(b.employee_id or 0)
        if not e:
            continue
        for key in b.figures or {}:
            # a leave type narrows the leave columns; the attendance counters (Late, Absent, ...) stay
            if key not in headers and (not kind or kind in key or not any(word in key for word in ("Leave", "Balance"))):
                headers.append(key)
        rows.append((e, b))
    table = [[e.name, e.station, dept(e), e.employee_group, b.grade, e.designation, MONTHS[b.period_month - 1], *[str((b.figures or {}).get(h, "")) for h in headers]] for e, b in rows]
    return Result("Leave Balance", ["S#", "Employee Name", "Station", "Department", "Employee Group", "Employee Grade", "Designation", "Month", *headers], numbered(table), subtitle=f"Year: {year}")


def _leave_requests(ctx: Ctx) -> list[tuple[ListRecord, dict[str, Any], dict[str, Any], Employee | None]]:
    kind = ctx.get("leave_type")
    return [item for item in request_rows(ctx, "leave-request", ("FromDate",)) if not kind or item[2].get("LeaveType") == kind]


@report("leaveRequest")
def leave_requests(ctx: Ctx) -> Result:
    rows = [[e.code, e.name, e.station, dept(e), e.employee_group, e.designation, v.get("LeaveType", ""), v.get("Duration", ""), v.get("FromDate", ""), v.get("ToDate", ""), v.get("Days", ""), v.get("Reason", ""), row.status, d.get("addedOn", "")]
            for row, d, v, e in _leave_requests(ctx) if e]
    return Result("Leave Request", ["S#", "Emp Code", "Emp Name", "Station Name", "Department Name", "Emp Group", "Designation", "Leave Type", "Duration", "From", "To", "Days", "Reason", "Status", "Added On"], numbered(rows))


@report("leaveSummary", "leaveTrend")
def leave_trend(ctx: Ctx) -> Result:
    kinds = sorted({v.get("LeaveType", "") for _r, _d, v, _e in _leave_requests(ctx)})
    counts: dict[str, Counter] = defaultdict(Counter)
    for row, _d, v, _e in _leave_requests(ctx):
        if row.status in engine.APPROVED:
            day = leave_service.parse_day(v.get("FromDate"))
            counts[f"{MONTHS[day.month - 1]} {day.year}" if day else "--"][v.get("LeaveType", "")] += Decimal(str(v.get("Days") or 0))  # type: ignore[assignment]
    rows = [[month, *[num(counts[month][k]) for k in kinds]] for month in counts]
    return Result("Leave Trend", ["S#", "Month", *kinds], numbered(rows))


@report("leaveLedger")
def leave_ledger(ctx: Ctx) -> Result:
    rows = []
    for row, _d, v, e in sorted(_leave_requests(ctx), key=lambda item: item[0].id):
        if e and row.status in engine.APPROVED:
            rows.append([f"{e.name} ({e.code})", v.get("LeaveType", ""), v.get("FromDate", ""), num(v.get("Days")), "0.00", "", v.get("Reason", "")])
    return Result("Leave Ledger Report", ["S#", "Employee", "Leave Type", "Action Date", "Debit", "Credit", "Balance", "Remarks"], numbered(rows))


# ---- Payroll reports ------------------------------------------------------------------------------------------------

_BEFORE_PAYROLL = set(REGISTRY)


def payslips(ctx: Ctx, months: list[tuple[int, int]] | None = None) -> list[tuple[Payslip, Employee]]:
    by_id = {e.id: e for e in ctx.employees}
    months = set(months or ctx.months())
    kind = ctx.get("payslip_type")
    setup = ctx.chosen("payroll_setup")
    out = []
    starts: dict[str, int] = {}
    for slip in ctx.db.scalars(select(Payslip).where(Payslip.employee_id.in_(list(by_id) or [0])).order_by(Payslip.year, Payslip.month, Payslip.id)):
        if (slip.year, slip.month) in months and slip.status != "Rejected" and (kind not in ("Salary", "FnF") or slip.payslip_type == kind) and (not setup or slip.payroll_setup in setup):
            if slip.status == "Pending" and engine.joined_after_period(ctx.db, slip, by_id[slip.employee_id], starts):
                continue  # a leftover payslip of somebody who joined after the period ended
            out.append((slip, engine.as_paid(slip, by_id[slip.employee_id])))
    return out


def _lines(slip: Payslip, key: str) -> list[list[Any]]:
    return list((slip.lines or {}).get(key) or [])


def _sum_titled(slip: Payslip, key: str, *needles: str) -> Decimal:
    return sum((engine.money(amount) for label, amount in _lines(slip, key) if any(n.lower() in str(label).lower() for n in needles)), Decimal(0))


def _label_amounts(slip: Payslip, key: str) -> list[tuple[str, Decimal]]:
    return [(str(label), engine.money(amount)) for label, amount in _lines(slip, key)]


def _attendance_figure(slip: Payslip, key: str) -> Decimal:
    return engine.money(((slip.lines or {}).get("attendance") or {}).get(key))


def _overtime(slip: Payslip) -> tuple[Decimal, Decimal]:
    """(hours, amount) of overtime on a payslip: 'Overtime (8 h)' lines, or the hours the salary sheet recorded."""
    hours = amount = Decimal(0)
    for label, value in _label_amounts(slip, "additions"):
        if label.lower().startswith("overtime"):
            amount += value
            found = re.search(r"\(([\d.]+)\s*h", label)
            hours += Decimal(found.group(1)) if found else Decimal(0)
    return hours or _attendance_figure(slip, "overtime_hours"), amount


SHEET_COLUMNS = ["S#", "Employee Code", "Employee Name", "Department", "Sub Department", "Designation", "Station", "Employee Group", "Employee Bank", "Account Title", "Account No",
                 "Joining Date", "Payment Method", "Employer Bank", "CNIC No", "Monthly Salary", "Attendance Days", "Earned Basic", "OT Hours", "OT Amount", "Other Allowance", "Gross Pay",
                 "Loan", "Other Deduction", "Total Deduction", "Net Pay", "Total Short Time", "Total Worked Hours", "Monthly Variance", "Salary Period", "Status"]
SHEET_MONEY_FROM, SHEET_MONEY_TO = 15, 28  # columns summed in the Total line (Monthly Salary .. Monthly Variance)


@report("salarysheet", "salaryreport")
def salary_sheet(ctx: Ctx) -> Result:
    salaries = {s.employee_id: s for s in ctx.db.scalars(select(EmployeeSalary))}
    accounts = employer_banks.accounts(ctx.db)
    rows = []
    for slip, e in payslips(ctx):
        salary = salaries.get(e.id)
        details = (salary.details if salary else None) or {}
        details = employer_banks.paid_to(e, details)
        earned = sum((v for label, v in _label_amounts(slip, "earnings") if label == "Basic Salary"), Decimal(0))
        allowances = sum((v for label, v in _label_amounts(slip, "earnings") if label != "Basic Salary"), Decimal(0))
        if not earned and not allowances:
            earned = slip.gross
        ot_hours, ot_amount = _overtime(slip)
        loan = sum((v for label, v in _label_amounts(slip, "deductions") if label.lower().startswith("loan")), Decimal(0))
        # Days before joining and after leaving are not earned, so they lower the gross pay instead of counting as deductions.
        unearned = sum((v for label, v in _label_amounts(slip, "deductions") if label.lower().startswith(("pre joining", "post leaving"))), Decimal(0))
        total_deduction = slip.deductions + slip.tax - unearned
        monthly = engine.money((slip.lines or {}).get("monthly_salary")) or (salary.monthly_gross if salary else slip.gross)
        rows.append([
            e.code, e.name, dept(e), e.sub_department, e.designation, e.station, e.employee_group, str(details.get("bank") or profile(e, "Bank")),
            str(details.get("accountTitle") or profile(e, "AccountTitle")), str(details.get("accountNo") or profile(e, "AccountNo")), e.joining_date or "--",
            str(details.get("paymentMethod") or "--"), employer_banks.bank_name(accounts, processing_entity(e, salary), details) or "--", e.cnic or "--", num(monthly),
            num(_attendance_figure(slip, "paid_days")), num(earned), num(ot_hours), num(ot_amount), num(allowances), num(slip.gross + slip.additions - unearned), num(loan),
            num(total_deduction - loan), num(total_deduction), num(slip.net), num(_attendance_figure(slip, "short_time")), num(_attendance_figure(slip, "worked_hours")),
            num(_attendance_figure(slip, "variance")), f"{MONTHS[slip.month - 1]} {slip.year}", "Hold" if slip.held else ("Disbursed" if slip.disbursed else slip.status),
        ])
    if ctx.on("sort_by_employee_code"):
        rows.sort(key=lambda r: r[0])
    table = numbered(rows)
    if rows:
        total = ["Total"] + [""] * 13
        total += [num(sum(engine.money(r[i - 1]) for r in rows)) for i in range(SHEET_MONEY_FROM, SHEET_MONEY_TO + 1)]
        table.append(["", *total, "", ""])
    return Result("Salary Sheet", SHEET_COLUMNS, table)


# Payroll Summary in the layout of FlowHCM's workbook (the names and the order it exports): who, payment and bank details, joining date and CNIC, the earnings, the deductions, the net.
PAYROLL_SUMMARY_COLUMNS = ["S#", "Salary Period", "EmployeeCode", "EmployeeName", "Status", "StationName", "DepartmentName", "EmployeeGroup", "Designation", "EmployeeStatus", "SubDepName",
                   "PaymentMethod", "Employee Bank Name", "Employee Branch Code", "Employee Ac #", "Employee Ac Title", "Employer Bank Name", "Employer Branch Name", "Employer Ac #",
                   "Employer Ac Title", "JoiningDate", "CnicNo", "BasicSalary", "TotalAllowances", "TotalEarnings", "CarDep", "IncomeTax", "LWPDeduction", "WorkFromHome", "Deductions",
                   "AbsenseDeduction", "MissingDeduction", "PreJoiningDeduction", "Loans", "Tax", "TotalDeductions", "Net Salary"]
PAYROLL_SUMMARY_FIRST_MONEY = PAYROLL_SUMMARY_COLUMNS.index("BasicSalary")
PAYROLL_SUMMARY_MONEY = PAYROLL_SUMMARY_COLUMNS[PAYROLL_SUMMARY_FIRST_MONEY:]
# the group titles above the columns: nothing over the first 11, then Others (PaymentMethod .. CnicNo), Total Earnings, Total Deductions, and nothing over the last two
PAYROLL_SUMMARY_BANDS = [("", 11), ("Others", 11), ("Total Earnings", 3), ("Total Deductions", 10), ("", 2)]
PAYROLL_SUMMARY_WIDTHS = [6, 15, 17, 30, 9, 15, 24, 18, 32, 18, 36, 16, 22, 20, 22, 30, 20, 26, 18, 26, 14, 17, 14, 16, 14, 12, 12, 14, 14, 14, 18, 18, 20, 12, 10, 16, 14]
PAYROLL_SUMMARY_HEADER_ROW = 7
# a deduction line goes to the first column whose words it contains; whatever matches none is in Deductions (EOBI, advances, provident fund, penalties ...)
PAYROLL_SUMMARY_DEDUCTION_WORDS = [("car dep", "CarDep"), ("lwp", "LWPDeduction"), ("work from home", "WorkFromHome"), ("absent", "AbsenseDeduction"), ("absence", "AbsenseDeduction"),
                           ("missing", "MissingDeduction"), ("pre joining", "PreJoiningDeduction"), ("income tax", "IncomeTax")]


def summary_deduction_column(label: str) -> str:
    lowered = label.lower().strip()
    column = next((name for needle, name in PAYROLL_SUMMARY_DEDUCTION_WORDS if needle in lowered), None)
    if column:
        return column
    if lowered.startswith("loan"):
        return "Loans"
    return "Tax" if re.search(r"\btax\b", lowered) else "Deductions"


def _whole_rupees(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def summary_amounts(slip: Payslip) -> dict[str, int]:
    """The money columns of a payslip in whole rupees. FlowHCM's Payroll Summary prints the whole gross salary under both BasicSalary and TotalAllowances (checked on its September
    workbook: all 25 rows, also where the Salary Sheet splits the basic), and TotalAllowances also takes the allowance requests; TotalEarnings adds every other addition; every
    deduction line is in exactly one column, so the deduction columns add up to TotalDeductions and TotalEarnings less TotalDeductions is the net."""
    cells: dict[str, Decimal] = defaultdict(Decimal)
    cells["BasicSalary"] = slip.gross
    cells["TotalAllowances"] = slip.gross + sum((v for label, v in _label_amounts(slip, "additions") if label.lower().startswith("allowance")), Decimal(0))
    cells["TotalEarnings"] = slip.gross + slip.additions
    for label, value in _label_amounts(slip, "deductions"):
        cells[summary_deduction_column(label)] += value
    cells["IncomeTax"] += slip.tax
    cells["TotalDeductions"] = slip.deductions + slip.tax
    cells["Net Salary"] = slip.net
    return {name: _whole_rupees(cells.get(name, Decimal(0))) for name in PAYROLL_SUMMARY_MONEY}


def _short_day(value: str) -> str:
    day = leave_service.parse_day(value)
    return day.strftime("%d/%b/%y") if day else (value or "")


@report("payrollsummary")
def payroll_summary(ctx: Ctx) -> Result:
    """Payroll Summary: one line per payslip in FlowHCM's workbook layout, a Total line, and the same layout as the Excel download (totals as SUBTOTAL formulas)."""
    found = payslips(ctx)
    salaries = {row.employee_id: row for row in ctx.db.scalars(select(EmployeeSalary).where(EmployeeSalary.employee_id.in_(list({e.id for _, e in found}) or [0])))}
    accounts = employer_banks.accounts(ctx.db)
    if ctx.on("sort_by_employee_code"):
        found.sort(key=lambda pair: (pair[0].year, pair[0].month, pair[1].code))
    lines: list[list[Any]] = []
    for slip, e in found:
        details = employer_banks.paid_to(e, salaries[e.id].details if e.id in salaries else None)
        employer = employer_banks.for_employee(accounts, processing_entity(e, salaries.get(e.id)), details)
        sub = e.sub_department or ""
        amounts = summary_amounts(slip)
        lines.append([f"{MONTHS[slip.month - 1]} {slip.year}", e.code, e.name, e.account_status, e.station, dept(e), e.employee_group, e.designation, e.employment_status,
                      sub if "->" in sub or not sub or not dept(e) else f"{dept(e)} -> {sub}", str(details.get("paymentMethod") or "--"),
                      str(details.get("bank") or profile(e, "Bank")), str(details.get("branchCode") or ""), str(details.get("accountNo") or profile(e, "AccountNo")),
                      str(details.get("accountTitle") or profile(e, "AccountTitle")), *[value or "-" for value in employer], _short_day(e.joining_date), e.cnic or "--",
                      *[amounts[name] for name in PAYROLL_SUMMARY_MONEY]])
    months = ctx.months()
    subtitle = f"From {MONTHS[months[0][1] - 1]} {months[0][0]}  To {MONTHS[months[-1][1] - 1]} {months[-1][0]}" if months else ""
    shown = [[str(at), *[f"{cell:,}" if isinstance(cell, int) else str(cell) for cell in line]] for at, line in enumerate(lines, start=1)]
    export = None
    if lines:
        sums = [sum(line[len(line) - len(PAYROLL_SUMMARY_MONEY) + at] for line in lines) for at in range(len(PAYROLL_SUMMARY_MONEY))]
        shown.append(["", "Total", *[""] * (PAYROLL_SUMMARY_FIRST_MONEY - 2), *[f"{value:,}" for value in sums]])
        first, last = PAYROLL_SUMMARY_HEADER_ROW + 1, PAYROLL_SUMMARY_HEADER_ROW + len(lines)
        total: list[Any] = ["Total"] + [None] * (len(PAYROLL_SUMMARY_COLUMNS) - 1)
        for name in PAYROLL_SUMMARY_MONEY:
            letter = get_column_letter(PAYROLL_SUMMARY_COLUMNS.index(name) + 1)
            total[PAYROLL_SUMMARY_COLUMNS.index(name)] = f"=SUBTOTAL(9,{letter}{first}:{letter}{last})"  # follows the filter, as the FlowHCM workbook's total does
        bands, at = [], 1
        for label, width in PAYROLL_SUMMARY_BANDS:
            bands.append([label, at, width])
            at += width
        export = {"columns": PAYROLL_SUMMARY_COLUMNS, "rows": [[at, *line] for at, line in enumerate(lines, start=1)], "total": total, "widths": PAYROLL_SUMMARY_WIDTHS, "money": PAYROLL_SUMMARY_MONEY,
                  "header_row": PAYROLL_SUMMARY_HEADER_ROW, "bands": bands, "subtitle": subtitle, "freeze": 5}
    return Result("Payroll Summary", PAYROLL_SUMMARY_COLUMNS, shown, subtitle=subtitle, spans=PAYROLL_SUMMARY_BANDS, export=export)

@report("payslip")
def payslip_lines(ctx: Ctx) -> Result:
    rows = []
    for slip, e in payslips(ctx):
        period = f"{MONTHS[slip.month - 1]} {slip.year}"
        for section, key in (("Earning", "earnings"), ("Addition", "additions"), ("Deduction", "deductions"), ("Employer", "employer")):
            for label, amount in _lines(slip, key):
                rows.append([f"{e.name} ({e.code})", period, section, str(label), num(amount)])
        rows.append([f"{e.name} ({e.code})", period, "Tax", "Income Tax", num(slip.tax)])
        rows.append([f"{e.name} ({e.code})", period, "Net", "Net Salary", num(slip.net)])
    return Result("Payslips", ["S#", "Employee", "Salary Period", "Section", "Item", "Amount"], numbered(rows))


@report("payrollanalysis")
def payroll_analysis(ctx: Ctx) -> Result:
    months = ctx.months()
    grid: dict[int, dict[tuple[int, int], Decimal]] = defaultdict(dict)
    names: dict[int, Employee] = {}
    for slip, e in payslips(ctx):
        grid[e.id][(slip.year, slip.month)] = slip.net
        names[e.id] = e
    rows = [[e.code, e.name, dept(e), *[num(grid[i].get(m, 0)) for m in months]] for i, e in sorted(names.items(), key=lambda kv: kv[1].name)]
    return Result("Payroll Analysis", ["S#", "Code", "Name", "Department", *[f"{MONTHS[m - 1]} {y}" for y, m in months]], numbered(rows))


def comparison_title(label: str) -> str:
    """'Bonus: Eid' and 'Bonus: Diwali' are both 'Bonus'; 'Allowance: Car Allowance' is 'Car Allowance'; 'Overtime (8 h)' is 'Overtime'."""
    head, _, rest = str(label).partition(":")
    title = rest.strip() if rest and head.strip() in ("Allowance", "Deduction") else head
    return re.sub(r"\s*\(.*\)$", "", title).strip() or str(label)


def comparison_cells(values: list[Decimal], money: bool = True) -> list[str]:
    """One cell per month, then the change from the first month to the last when there are two or more."""
    show = num if money else (lambda v: str(int(v)))
    cells = [show(v) for v in values]
    return cells + [show(values[-1] - values[0])] if len(values) > 1 else cells


@report("payrollcomparison")
def payroll_comparison(ctx: Ctx) -> Result:
    months = ctx.months()
    if len(months) == 1:
        # One month chosen: compare it with the month before (Variance Type "Month") or the same month a year before ("Year").
        year, month = months[0]
        before = (year - 1, month) if ctx.get("variance_type") == "Year" else ((year - 1, 12) if month == 1 else (year, month - 1))
        months = [before, months[0]]
    earnings: dict[str, dict[tuple[int, int], Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    deductions: dict[str, dict[tuple[int, int], Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    counts: dict[tuple[int, int], int] = Counter()
    totals = {"earnings": defaultdict(Decimal), "deductions": defaultdict(Decimal), "net": defaultdict(Decimal)}
    for slip, _e in payslips(ctx, months):
        key = (slip.year, slip.month)
        counts[key] += 1
        for section, bucket in (("earnings", earnings), ("additions", earnings)):
            for label, value in _label_amounts(slip, section):
                bucket[comparison_title(label)][key] += value
        for label, value in _label_amounts(slip, "deductions"):
            deductions[comparison_title(label)][key] += value
        if slip.tax:
            deductions["Income Tax"][key] += slip.tax
        totals["earnings"][key] += slip.gross + slip.additions
        totals["deductions"][key] += slip.deductions + slip.tax
        totals["net"][key] += slip.net
    # Some months only know the total of salary and allowances (a loaded payroll summary): then every month is shown as that one line.
    if any(earnings.get("Total Allowances", {}).get(k) for k in counts):
        merged: dict[tuple[int, int], Decimal] = defaultdict(Decimal)
        for title in ("Basic Salary", "Other Allowance", "Total Allowances"):
            for key, value in earnings.pop(title, {}).items():
                merged[key] += value
        earnings["Basic Salary & Allowances"] = merged
    # Earnings lines of a payslip that carries none (an older payslip) are its gross.
    for key in {k for k in counts if totals["earnings"][k] and not any(earnings[t].get(k) for t in earnings)}:
        earnings["Basic Salary"][key] += totals["earnings"][key]

    def block(source: dict[str, dict[tuple[int, int], Decimal]], total: dict[tuple[int, int], Decimal]) -> list[list[str]]:
        lines = sorted(source.items(), key=lambda item: (-sum(item[1].values()), item[0]))
        out = [[name, *comparison_cells([values.get(m, Decimal(0)) for m in months])] for name, values in lines]
        out.append(["TOTAL", *comparison_cells([total.get(m, Decimal(0)) for m in months])])
        return out

    rows: list[list[str]] = []
    headers: dict[int, str] = {}

    def section(title: str, lines: list[list[str]]) -> None:
        headers[len(rows)] = title
        rows.extend([["" if line[0].upper() == "TOTAL" else str(i), *line] for i, line in enumerate(lines, start=1)])

    summary = [["Allowance/Basic", *comparison_cells([totals["earnings"].get(m, Decimal(0)) for m in months])],
               ["Deduction", *comparison_cells([totals["deductions"].get(m, Decimal(0)) for m in months])],
               ["Total", *comparison_cells([totals["earnings"].get(m, Decimal(0)) + totals["deductions"].get(m, Decimal(0)) for m in months])]]
    section("Summary", summary)
    section("Allowances", block(earnings, totals["earnings"]))
    section("Deduction", block(deductions, totals["deductions"]))
    section("Net Pay", [["Net Salary", *comparison_cells([totals["net"].get(m, Decimal(0)) for m in months])]])
    section("No. Of Payslip", [["No Of PaySlip", *comparison_cells([Decimal(counts.get(m, 0)) for m in months], money=False)]])
    first, last = months[0], months[-1]
    salaries = {row.employee_id: row.monthly_gross for row in ctx.db.scalars(select(EmployeeSalary))}
    pad = [""] * (len(months) + (1 if len(months) > 1 else 0))
    empty = [["-- No Record Found --", *pad]]

    def people_in(kind: str) -> list[tuple[date, Employee]]:
        found = []
        for e in ctx.employees:
            day = leave_service.parse_day(e.joining_date if kind == "join" else str((e.profile or {}).get("LeavingDate") or ((e.profile or {}).get("_rehire") or {}).get("left") or ""))
            if day and (first[0], first[1]) <= (day.year, day.month) <= (last[0], last[1]):
                found.append((day, e))
        return found

    joiners = people_in("join")
    if joiners:
        lines = []
        for joined, e in sorted(joiners, key=lambda item: (item[0], item[1].code)):
            lines.append([f"{e.name} ({e.code}), Joining {fmt(joined)}", *[num(salaries.get(e.id, 0)) if (joined.year, joined.month) == m else "" for m in months], *([""] if len(months) > 1 else [])])
        section("New Employee's Joining", lines)
    else:
        section("New Employee's Joining", empty)
    leavers = people_in("leave")
    if leavers:
        lines = []
        for left, e in sorted(leavers, key=lambda item: (item[0], item[1].code)):
            lines.append([f"{e.name} ({e.code}), Leaving {fmt(left)}", *[num(salaries.get(e.id, 0)) if (left.year, left.month) == m else "" for m in months], *([""] if len(months) > 1 else [])])
        section("Old Employee's Exit", lines)
    else:
        section("Old Employee's Exit", empty)
    return Result("Payroll Comparison", ["S#", "Title Name", *[f"{MONTHS[m - 1]} {y}" for y, m in months], *(["Difference"] if len(months) > 1 else [])], rows, headers=headers)


@report("netPayables", "salaryAdvice")
def net_payables(ctx: Ctx) -> Result:
    """Salary Advice: people paid that month. Default Bank lists only those with a bank account; Include Final Settlement keeps FnF slips."""
    method = ctx.get("payment_method")
    include_fnf = ctx.on("include_final_settlement") or ctx.get("payslip_type") == "FnF"
    extra_names = [name for name in ("Station", "Department", "Group") if name in ctx.extras]
    letter_rows: list[list[str]] = []
    letter_total = Decimal(0)
    rows = []
    salaries = {s.employee_id: s for s in ctx.db.scalars(select(EmployeeSalary))}
    accounts = employer_banks.accounts(ctx.db)
    employer_filter = employer_banks.short_bank(ctx.get("employer_s_bank")).lower()
    employee_filter = {employer_banks.short_bank(item).lower() for item in ctx.chosen("employee_s_bank")}
    branch_filter = ctx.get("branch").lower()

    def banks_match(e: Employee, details: dict[str, Any]) -> bool:
        """The Employer's Bank, Employee's Bank and Branch filters of the form."""
        details = employer_banks.paid_to(e, details)
        if employee_filter and employer_banks.short_bank(str(details.get("bank") or profile(e, "Bank"))).lower() not in employee_filter:
            return False
        if employer_filter or branch_filter:
            bank, branch, _number, title = employer_banks.for_employee(accounts, processing_entity(e, salaries.get(e.id)), details)
            if employer_filter and employer_banks.short_bank(bank).lower() != employer_filter:
                return False
            if branch_filter and branch_filter not in (branch.lower(), f"{branch} - {title}".lower() if title else branch.lower()):
                return False
        return True

    sheet = bank_advice.SHEET_FORMATS.get(ctx.p.get("format", ""))
    if sheet:  # the bank's own upload sheet: the same people, in the exact columns the bank reads
        year, month = ctx.months()[0]
        pairs = [(slip, e) for slip, e in payslips(ctx) if (include_fnf or slip.payslip_type != "FnF") and banks_match(e, (salaries[e.id].details if e.id in salaries else None) or {})]
        found = {e.id: e for _slip, e in pairs}
        lines, skipped = bank_advice.build(ctx.db, year, month, list(found.values()), ctx.get("employee_group"), "", "", sheet)
        waiting = sum(1 for slip, _e in pairs if slip.status not in engine.APPROVED)
        what = {"FT": "payments to UBL accounts (FT).", "IBFT": "payments to other banks (IBFT)."}.get(sheet, "payments to other banks (IBFT) and to UBL accounts (FT), one after the other; the bank takes them as two files, so download each one separately.")
        notes = ["The file the bank takes: " + what + " Only approved, not held payslips of people paid by bank transfer are included."]
        if waiting:
            notes.append(f"{waiting} payslip(s) of {MONTHS[month - 1]} {year} are still Pending: approve them in Payslip Approvals (saving a payroll leaves a payslip Pending unless the Employee Payslips approval chain is Auto Approved), then generate the sheet again.")
        if skipped:
            notes.append(f"Left out: {len(skipped)} (on hold, no net salary, or not paid by bank transfer).")
        name = "IBFT & FT" if sheet == bank_advice.BOTH else sheet
        return Result(f"{name} Sheet Format", bank_advice.HEADER, [bank_advice.sheet_row({**line, "remarks": ""}) for line in lines], file_name=f"{name.replace(' & ', 'and')}SheetFormat", csv=True, note=" ".join(notes))
    for slip, e in payslips(ctx):
        if slip.payslip_type == "FnF" and not include_fnf:
            continue
        details = (salaries.get(e.id).details if salaries.get(e.id) else {}) or {}  # type: ignore[union-attr]
        pay = str(details.get("paymentMethod") or "")
        if method and pay != method:
            continue
        if not banks_match(e, details):
            continue
        details = employer_banks.paid_to(e, details)
        account = str(details.get("accountNo") or "")
        if method == "Bank" and not account:
            continue  # the advice is for people who have a bank account
        extra = [e.station if name == "Station" else dept(e) if name == "Department" else e.employee_group for name in extra_names]
        rows.append([e.code, e.name, *extra, pay or "--", str(details.get("bank") or ""), account, num(slip.net)])
        shown = {"Station": e.station, "Department": dept(e), "Group": e.employee_group, "Designation": e.designation}
        letter_rows.append([e.code, e.name, str(details.get("accountTitle") or profile(e, "AccountTitle") or "--"), *[shown[name] or "--" for name in _ADVICE_EXTRAS if name in ctx.extras],
                            pay or "--", account or "--", str(details.get("branchCode") or "--"), num(slip.net)])
        letter_total += slip.net
    columns = ["S#", "Employee Code", "Employee Name", *extra_names, "Payment Method", "Bank", "Account No", "Net Payable"]
    title = "Salary Advice" if ctx.p.get("format") or extra_names else "Net Payables"
    result = Result(title, columns, numbered(rows), file_name="NetPayables")  # the table is what Excel downloads
    if ctx.p.get("format") and rows:
        result.documents = [_salary_advice_letter(ctx, letter_rows, num(letter_total))]
    return result


_ADVICE_EXTRAS = ("Station", "Department", "Group", "Designation")


def _salary_advice_letter(ctx: Ctx, lines: list[list[str]], total: str) -> dict[str, Any]:
    """Salary Advice as FlowHCM prints it: company name, "Salary Advice For The Month of ...", a letter to the bank manager, the people with their account details, the total
    and the signatures. Include Cheque Detail and Employee Signature add their columns; Single Signature leaves one signature."""
    from app.services import payslip_sheet

    shown = [name for name in _ADVICE_EXTRAS if name in ctx.extras]
    cheque, signature = ctx.on("include_cheque_detail"), ctx.on("employee_signature")
    columns = ["S#", "Employee Code", "Employee Name", "Account Title", *shown, "Payment Method", "Account Number", "Branch Code", "Amount", *(["Cheque No", "Cheque Date"] if cheque else []), *(["Employee Signature"] if signature else [])]
    cheque_cells = [ctx.p.get("cheque_number", "").strip() or "--", ctx.p.get("cheque_date", "").strip() or "--"] if cheque else []
    table = [[str(at), *line, *cheque_cells, *([""] if signature else [])] for at, line in enumerate(lines, start=1)]
    last = [""] * len(columns)
    last[0], last[columns.index("Amount")] = "Total Amount", total
    sections: list[dict[str, Any]] = []
    if ctx.on("show_company_header_in_pdf_and_excel"):
        sections.append({"type": "title", "text": payslip_sheet.company(ctx.db)})
    month = f"{ctx.p.get('month', '')} {ctx.p.get('year', '')}".strip()
    sections += [
        {"type": "title", "text": "Salary Advice"}, {"type": "text", "text": f"Salary Advice For The Month of {month}"}, {"type": "text", "text": datetime.now().strftime("%d/%B/%Y %I:%M %p")},
        {"type": "text", "text": "The Manager"}, {"type": "text", "text": "Sir,"}, {"type": "text", "text": "Kindly debit to transfer salary amount in their account."},
        {"type": "text", "text": "Detail as follows:"}, {"type": "table", "columns": columns, "rows": [*table, last], "boldLast": True}, {"type": "text", "text": "Best Regards"},
        {"type": "kv", "columns": 2, "pairs": [["Authorize Signatory", ""]] if ctx.on("single_signature") else [["Authorize Signatory", ""], ["Authorize Signatory", ""]]},
    ]
    return {"title": "Salary Advice", "sections": sections}


@report("salarypayoutreport")
def salary_payout(ctx: Ctx) -> Result:
    salaries = {s.employee_id: s for s in ctx.db.scalars(select(EmployeeSalary))}
    totals: Counter = Counter()
    for slip, e in payslips(ctx):
        details = (salaries.get(e.id).details if salaries.get(e.id) else {}) or {}  # type: ignore[union-attr]
        totals[str(details.get("paymentMethod") or "Not set")] += slip.net  # type: ignore[assignment]
    return Result("Salary Payout", ["Mode Of Payment", "Amount"], [[k, num(v)] for k, v in sorted(totals.items())])


@report("taxliabilityreport", "taxreconciliationreport", "MonthlyTaxReport", "YearlyTaxComputation", "yearlytaxreport", "employeewisefbrtaxreport")
def tax_report(ctx: Ctx) -> Result:
    rows = [[e.code, e.name, dept(e), e.designation, e.cnic, f"{MONTHS[s.month - 1]} {s.year}", num(s.gross), num(s.additions), num(s.tax)] for s, e in payslips(ctx)]
    total = sum((engine.money(r[8]) for r in rows), Decimal(0))
    table = numbered(rows)
    if rows:
        table.append(["", "Total", "", "", "", "", "", "", "", num(total)])
    return Result("Tax Report", ["S#", "Employee Code", "Employee Name", "Department", "Designation", "CNIC", "Salary Period", "Gross Salary", "Additions", "Income Tax"], table)


@report("eobiReport")
def eobi(ctx: Ctx) -> Result:
    rows = []
    for slip, e in payslips(ctx):
        emp, comp = _sum_titled(slip, "deductions", "eobi"), _sum_titled(slip, "employer", "eobi")
        if emp or comp:
            rows.append([e.code, e.name, e.station, dept(e), e.employee_group, e.designation, f"{MONTHS[slip.month - 1]} {slip.year}", num(emp), num(comp), num(emp + comp)])
    return Result("EOBI Report", ["S#", "Employee Code", "Employee Name", "Station", "Department", "Group", "Designation", "Salary Period", "Employee Share", "Employer Share", "Total"], numbered(rows))


@report("providentfundsreport", "VoluntaryPensionSchemeReport", "pfledger")
def provident_fund(ctx: Ctx) -> Result:
    rows = []
    for slip, e in payslips(ctx):
        emp, org = _sum_titled(slip, "deductions", "provident fund", "voluntary pension"), _sum_titled(slip, "employer", "provident fund", "voluntary pension")
        if emp or org:
            rows.append([e.code, e.name, e.station, dept(e), e.employee_group, e.designation, f"{MONTHS[slip.month - 1]} {slip.year}", num(emp), num(org), num(emp + org)])
    return Result("Provident Fund Report", ["S#", "Code", "Name", "Station", "Department", "Group", "Designation", "Salary Period", "Employee's Share", "Organization's Share", "Total"], numbered(rows))


def _percent(change: Decimal, before: Decimal) -> str:
    return f"{change / before * 100:.2f}%" if before else "--"


@report("salaryhistoryreport", "salarychange", "IncrementDecrementReport")
def salary_changes(ctx: Ctx) -> Result:
    rows = []
    for row, d, v, e in request_rows(ctx, "salary-changes"):
        if e and row.status in engine.APPROVED:
            up = v.get("AmountType", "Incremented") == "Incremented"
            amount = engine.money(v.get("Amount"))
            before, after = engine.money(v.get("PreviousSalary")), engine.money(v.get("NewSalary"))
            rows.append([e.name, e.code, e.station, dept(e), e.employee_group, e.designation, e.employment_status, str(v.get("EffectiveDate") or v.get("Date", "")), "Incremented" if up else "Decremented",
                         num(amount) if up else "0.00", "0.00" if up else num(amount), _percent(amount, before) if up else "--", "--" if up else _percent(amount, before),
                         num(before) if before else "--", num(after) if after else "--", str(v.get("Description") or v.get("Title") or "")])
    rows.sort(key=lambda r: (r[7], r[1]))
    return Result("Salary Change Report", ["S#", "Employee Name", "Employee Code", "Station", "Department", "Employee Group", "Designation", "Employee Type", "Effective Date",
                                           "Salary Change Type", "Incremented Amount", "Decremented Amount", "Incremented Percentage", "Decremented Percentage", "Previous Salary",
                                           "Salary After Change", "Narration"], numbered(rows))


def _request_report(title: str, screen: str, columns: list[tuple[str, str]], date_keys: tuple[str, ...] = ("Date",), money_keys: tuple[str, ...] = ("Amount",)) -> Callable[[Ctx], Result]:
    def provider(ctx: Ctx) -> Result:
        rows = []
        total = Decimal(0)
        for row, data, v, e in request_rows(ctx, screen, date_keys):
            if e is None or row.status not in engine.APPROVED and not ctx.get("status"):
                continue
            rows.append([e.code, e.name, e.station, dept(e), e.employee_group, e.designation, *[num(v.get(k)) if k in money_keys else str(v.get(k, "")) for _label, k in columns], row.status])
            total += engine.money(v.get(money_keys[0])) if money_keys else Decimal(0)
        table = numbered(rows)
        if rows and money_keys:
            table.append(["", "Total", "", "", "", "", "", *[num(total) if column[1] == money_keys[0] else "" for column in columns], ""])
        return Result(title, ["S#", "Employee Code", "Employee Name", "Station", "Department", "Group", "Designation", *[c[0] for c in columns], "Status"], table)
    return provider


for _id, _title, _screen, _cols in [
    ("advancesalaryreport", "Advance Salary Report", "advance-salary", [("Title", "Title"), ("Date", "Date"), ("Amount", "Amount")]),
    ("allowancereport", "Allowance Report", "allowance", [("Title", "Title"), ("Allowance Type", "AllowanceType"), ("Date", "Date"), ("Taxable", "IsTaxable"), ("Amount", "Amount")]),
    ("allowanceRequestReport", "Allowance Request Report", "allowance", [("Title", "Title"), ("Date", "Date"), ("Amount", "Amount")]),
    ("bonusreport", "Bonus Report", "bonus", [("Title", "Title"), ("Bonus Date", "Date"), ("Bonus Type", "BonusType"), ("Bonus Amount", "Amount")]),
    ("deduction", "Deduction Report", "deduction", [("Title", "Title"), ("Deduction Type", "DeductionType"), ("Date", "Date"), ("Amount", "Amount")]),
    ("deductionReq", "Deduction Request Report", "deduction", [("Title", "Title"), ("Date", "Date"), ("Amount", "Amount")]),
    ("reimbursement", "Reimbursement Report", "reimbursement", [("Title", "Title"), ("Category", "Category"), ("Item", "Item"), ("Receipt No", "ReceiptNo"), ("Include in Payslip", "IncludeInPayslip"), ("Amount", "Amount")]),
    ("OverTimeRequestForAllEmployeesReport", "Overtime Request Report", "overtime-request", [("Title", "Title"), ("Date", "Date"), ("Weekday Hrs", "WeekdayHours"), ("Holiday Hrs", "HolidayHours"), ("Gazetted Hrs", "GazettedHours")]),
    ("LeaveEncashmentreport", "Leave Encashment Report", "leave-encashment", [("Leave Type", "LeaveType"), ("Days", "Days"), ("Effected Date", "Date"), ("Include in Payslip", "IncludeInPayslip")]),
    ("GratuitywithdrawReportForAllEmployeesReport", "Gratuity Withdraw Report", "gratuity-withdrawal", [("Title", "Title"), ("Date", "Date"), ("Amount", "Amount")]),
    ("pfwithdrawalreport", "PF Withdrawal Report", "pf-withdrawal", [("Title", "Title"), ("Date", "Date"), ("Amount", "Amount")]),
    ("PfwithdrawReportForAllEmployeesReport", "PF Withdrawal Report", "pf-withdrawal", [("Title", "Title"), ("Date", "Date"), ("Amount", "Amount")]),
    ("holdsalaryreport", "Hold Salary Report", "hold-salary", [("From Date", "FromDate"), ("Description", "Description")]),
    ("loanSchedule", "Loan Report", "loan-request", [("Title", "Title"), ("Loan Type", "LoanType"), ("Loan Date", "LoanDate"), ("Loan Amount", "LoanAmount"), ("Monthly Repayment", "MonthlyRepaymentAmount"), ("Repayment Start", "RepaymentStartDate")]),
]:
    _money = ("Amount",) if any(k == "Amount" for _l, k in _cols) else (_cols[3][1],) if _id == "loanSchedule" else ()
    REGISTRY[_id] = _request_report(_title, _screen, _cols, ("Date", "LoanDate", "FromDate"), _money)


@report("loanreport", "LoanLedgerReport")
def loan_balance(ctx: Ctx) -> Result:
    rows = []
    for row, d, v, e in request_rows(ctx, "loan-request", ("LoanDate",)):
        if e is None or row.status not in engine.APPROVED:
            continue
        amount, repaid = engine.money(v.get("LoanAmount")), engine._loan_repaid(ctx.db, e.id, row.id, (9999, 12))
        rows.append([e.code, e.name, e.station, dept(e), e.employee_group, e.designation, v.get("LoanType", ""), v.get("Title", ""), v.get("LoanDate", ""), num(amount), num(repaid), num(amount - repaid)])
    return Result("Loan Balance Report", ["S#", "Code", "Name", "Station", "Department", "Group", "Designation", "Loan Type", "Title", "Loan Date", "Loan Amount", "Repaid", "Pending"], numbered(rows))


@report("manualovertimereport", "OvertimeDetailReport", "overtimereport")
def overtime(ctx: Ctx) -> Result:
    rows = []
    for row, d, v, e in request_rows(ctx, "overtime-request"):
        if e is None or row.status not in engine.APPROVED:
            continue
        hours = sum((engine.money(v.get(k)) for k in ("WeekdayHours", "HolidayHours", "GazettedHours", "SpecialHours")), Decimal(0))
        salary = ctx.db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == e.id))
        gross = salary.monthly_gross if salary else Decimal(0)
        rate = gross / Decimal(30) / Decimal(8)
        rows.append([e.code, e.name, e.sub_department, num(gross), num(rate), str(hours), num(hours * rate), v.get("Date", "")])
    return Result("Overtime Summary", ["S#", "Code", "Name", "Sub Department", "Gross Salary", "OT Rate / Hour", "OT Hour", "OT Amount", "Date"], numbered(rows))


@report("graduityledger", "gratuityBalance")
def gratuity(ctx: Ctx) -> Result:
    rows = []
    for row, d, v, e in request_rows(ctx, "gratuity-withdrawal"):
        if e and row.status in engine.APPROVED:
            rows.append([f"{e.name} ({e.code})", v.get("Date", ""), "0.00", num(v.get("Amount")), "", v.get("Title", "")])
    return Result("Gratuity Ledger Report", ["S#", "Employee", "Date", "Debit Amount", "Credit Amount", "Balance", "Remarks"], numbered(rows))


@report("penaltyreport")
def penalty(ctx: Ctx) -> Result:
    rows = []
    for year, month in ctx.months():
        for s in att.close_summary(ctx.db, sort_rows(ctx, ctx.employees), year, month, ctx.today):
            if s.absent or s.lwop or s.penalty:
                e = s.employee
                rows.append([e.code, e.name, dept(e), f"{MONTHS[month - 1]} {year}", str(s.absent), str(s.missing), str(s.lwop), str(s.penalty)])
    return Result("Penalty Report", ["S#", "Code", "Name", "Department", "Month", "Absent", "Missing", "Leave Without Pay", "Penalty Days"], numbered(rows))


@report("salaryDistributionReport")
def salary_distribution(ctx: Ctx) -> Result:
    rows = []
    slips = {s.employee_id: s for s, _e in payslips(ctx)}
    for e in sort_rows(ctx, ctx.employees):
        for r in records(ctx.db, "payroll-salary-distribution"):
            if str(r.cells[0]).endswith(f"({e.code})") and e.id in slips:
                for line in r.cells[1] if len(r.cells) > 1 and isinstance(r.cells[1], list) else []:
                    station, _, percent = str(line).partition(":")
                    rows.append([e.code, e.name, station.strip(), f"{percent.strip()}%", num(slips[e.id].net * engine.money(percent) / 100)])
    return Result("Salary Distribution Report", ["S#", "Employee Code", "Employee Name", "Station", "Percentage", "Amount"], numbered(rows))


# ---- Employee separation reports ------------------------------------------------------------------------------------

PAYROLL_IDS = (set(REGISTRY) - _BEFORE_PAYROLL) | {"finalSettlement"}
# Reports that print ID numbers, bank details or personal profiles: they need read:sensitive as well, as the employee screens do.
SENSITIVE_IDS = {"employeeprofile", "employeeCard", "employeelistreport", "employeedependantreport", "employeehistory"}


@report("employeeClearance")
def exit_report(ctx: Ctx) -> Result:
    rows = []
    for row, d, v, e in request_rows(ctx, "employee-exit", ("LeavingDate",)):
        policy = d.get("policy") or {}
        rehire_from = str(policy.get("rehireAfter") or ("Never" if policy.get("rehire") == "No" else ""))
        rows.append([e.code, e.name, e.station, dept(e), v.get("ExitType", ""), str(v.get("ResignReason") or v.get("TerminationReason") or ""), v.get("LeavingDate", ""), v.get("Reason", ""),
                     str(policy.get("rehire") or v.get("RehireEligible") or ""), str(policy.get("cooling") or ""), rehire_from, "Yes" if policy.get("noticeDeduction") else "No" if policy else "",
                     str(d.get("clearance", "")), str(d.get("interview", "")), str(d.get("settlement", ""))])  # type: ignore[union-attr]
    return Result("Employee Exit", ["S#", "Employee Code", "Employee Name", "Station", "Department", "Exit Type", "Separation Reason", "Leaving Date", "Reason", "Eligible for Rehire", "Cooling Off",
                                    "Can Rejoin From", "Notice Deduction", "Clearance", "Exit Interview", "Settlement"], numbered(rows))


@report("clearanceReport")
def clearance_report(ctx: Ctx) -> Result:
    rows = []
    for row, d, v, e in request_rows(ctx, "clearance", ("LeavingDate",)):
        route = " > ".join(f"{s.get('name')}" for s in d.get("route") or [])
        rows.append([e.code, e.name, v.get("ExitType", ""), v.get("LeavingDate", ""), str(d.get("template", "")), route, row.status])  # type: ignore[union-attr]
    return Result("Clearance Report", ["S#", "Employee Code", "Employee Name", "Exit Type", "Leaving Date", "Clearance Template", "Approvers", "Status"], numbered(rows))


@report("ExitInterviewReport")
def interview_report(ctx: Ctx) -> Result:
    wanted = ctx.get("evaluation_status")
    rows = []
    for row, d, v, e in request_rows(ctx, "exit-interview", ("LeavingDate",)):
        if wanted and str(d.get("evaluation", "")) != wanted:
            continue
        rows.append([e.code, e.name, v.get("ExitType", ""), v.get("LeavingDate", ""), str(d.get("template", "")), str(d.get("interviewDate", "")), str(d.get("evaluation", "")), str(d.get("interviewedBy", "")), row.status])  # type: ignore[union-attr]
    return Result("Exit Interview Report", ["S#", "Employee Code", "Employee Name", "Exit Type", "Leaving Date", "Template", "Interview Date", "Evaluation", "Interviewed By", "Status"], numbered(rows))


@report("finalSettlement")
def fnf_report(ctx: Ctx) -> Result:
    ctx.p.setdefault("payslip_type", "FnF")
    ctx.p["payslip_type"] = "FnF"
    rows = []
    for slip, e in payslips(ctx):
        rows.append([e.code, e.name, e.designation, (slip.lines or {}).get("leavingDate", ""), str((slip.lines or {}).get("proRata", "")), num(slip.gross), num(slip.additions), num(slip.deductions), num(slip.tax), num(slip.net), slip.status])
    return Result("Final Settlement Report", ["S#", "Employee Code", "Employee Name", "Designation", "Leaving Date", "Days Worked", "Gross Salary", "Additions", "Deductions", "Income Tax", "FnF Total", "Status"], numbered(rows))


# Report modules added after the first engine: each registers providers with @report (a later one replaces an earlier one of the same id).
import importlib  # noqa: E402

for _name in ("reports_hr", "reports_attendance", "reports_tax", "reports_payroll", "reports_lists", "reports_separation"):
    PAYROLL_IDS = PAYROLL_IDS | set(getattr(importlib.import_module(f"app.services.{_name}"), "PAYROLL_IDS", ()))

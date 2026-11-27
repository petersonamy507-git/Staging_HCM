"""Reading FlowHCM Excel exports into the database, and writing employees back out in the same template layout."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import openpyxl
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Department, Employee, LeaveBalance, LeaveQuota, ListRecord, WorkSchedule
from app.services import rehire as rehire_service
from app.services import safe_zip
from app.services.employer_banks import employee_bank

MONTHS = {name: index for index, name in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"], 1)}
BLANK = {"", "none", "null", "n/a", "--"}


def text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d-%b-%Y")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def clean(value) -> str:
    """Text for a column where '--', 'None' and 'N/A' mean 'nothing'."""
    result = text(value)
    return "" if result.lower() in BLANK else result


def number(value) -> Decimal:
    try:
        return Decimal(text(value) or "0").quantize(Decimal("0.01"))
    except InvalidOperation:
        return Decimal("0.00")


def parse_date(value) -> date | None:
    raw = text(value)
    for fmt in ("%d-%B-%Y", "%d-%b-%Y", "%d-%b-%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def iso_date(value, past: bool = False) -> str:
    """The workbook's day ('19-Oct-26', two-digit years) as YYYY-MM-DD; unreadable text is kept as it was.

    ``past`` is for birthdays: a two-digit year that lands in the future belongs to the previous century."""
    raw = clean(value)
    day = parse_date(raw)
    if not day:
        return raw
    if past and day > date.today():
        day = day.replace(year=day.year - 100)
    return day.isoformat()


# profile columns holding a day; stored as YYYY-MM-DD so reports and date maths can read them
PROFILE_DATES = {
    "ConfirmationDate", "ContractStartDate", "ContractEndDate", "ResignDate", "LeavingDate", "CnicExpiryDate", "CnicIssuanceDate",
    "EmiratesIDIssuanceDate", "EmiratesIDExpiryDate", "EobiEntryDate", "PassportIssuanceDate", "PassportExpiryDate",
    "VisaIssuanceDate", "VisaExpiryDate", "HealthInsurancePolicyIssuanceDate", "HealthInsurancePolicyExpiryDate",
}


def cut(value: str, size: int) -> str:
    return value[:size]


def read_rows(source) -> list[list]:
    """``source`` is a path or a binary file object."""
    safe_zip.check_workbook(source)
    workbook = openpyxl.load_workbook(source, read_only=True, data_only=True)
    rows = [list(row) for row in workbook.worksheets[0].iter_rows(values_only=True)]
    if len(workbook.worksheets) > 1:
        from app.services import report_import

        if report_import.kind_of(rows) == "employee-bank-details":  # one sheet per company, all of them are the data
            for sheet in workbook.worksheets[1:]:
                rows.extend(list(row) for row in sheet.iter_rows(values_only=True))
    return rows


def header_at(rows: list[list], first_cell: str) -> int:
    for index, row in enumerate(rows[:15]):
        if first_cell in [text(cell) for cell in row]:
            return index
    raise ValueError(f"No header row containing {first_cell!r}")


def kind_of(rows: list[list]) -> str:
    first = [text(cell) for cell in rows[0]] if rows else []
    if first[:1] == ["EmployeeCode"]:
        return "employees"
    titles = " ".join(text(cell) for row in rows[:4] for cell in row).lower()
    if "leave quota report" in titles:
        return "leave-quota"
    if "leave balance report" in titles:
        return "leave-balance"
    if "work schedule" in titles:
        return "work-schedule"
    from app.services import report_import

    found = report_import.kind_of(rows)
    if found:
        return found
    raise ValueError("Unrecognised workbook layout")


# ---------------------------------------------------------------------------------------------------------------
# employees

EMPLOYEE_MAPPED = {
    "EmployeeCode", "PunchCode", "Email", "EmployeeReportsTo", "AllowAttendanceFromMobile",
    "AllowAttendanceFromWeb", "RoleTemplate", "DateOfBirth", "CnicNo", "EmiratesID", "Country", "Province", "City", "Area",
    "Vendor", "Station", "Department", "SubDepartment", "Designation", "Division", "Grade", "EmployeeStatus",
    "EmployeeGroup", "JoiningDate", "Status",
}

# name-only constants that can be filled from the employee file: constant id -> (column, builder of cells)
CONSTANT_SOURCES = {
    "employee-group": ("EmployeeGroup", lambda v, row: [v]),
    "division": ("Division", lambda v, row: [v, ""]),
    "grade": ("Grade", lambda v, row: [v]),
    "designation": ("Designation", lambda v, row: [v, ""]),
    "nationality": ("Nationality", lambda v, row: [v]),
    "employee-bank": ("Bank", lambda v, row: [v, ""]),
}


def employee_fields(db: Session, record: dict, departments: dict[str, Department], code: str) -> tuple[dict, dict, int]:
    """The Employee columns and profile entries one template row stands for, and how many departments it had to create."""
    new_departments = 0
    department_name = clean(record.get("Department"))
    department = departments.get(department_name.lower()) if department_name else None
    if department_name and not department:
        department = Department(name=cut(department_name, 120), code="", is_active=True, created_by="Import")
        db.add(department)
        db.flush()
        departments[department_name.lower()] = department
        new_departments += 1

    name = " ".join(part for part in (text(record.get("FirstName")), text(record.get("LastName"))) if part)
    profile = {key: iso_date(value) if key in PROFILE_DATES else text(value) for key, value in record.items() if key not in EMPLOYEE_MAPPED and clean(value)}
    if profile.get("Bank"):
        profile["Bank"] = employee_bank(profile["Bank"])
    values = {
        "punch": cut(text(record.get("PunchCode")), 30),
        "name": cut(name or code, 160),
        "cnic": cut(clean(record.get("CnicNo")), 30),
        "emirates_id": cut(clean(record.get("EmiratesID")), 30),
        "username": cut(clean(record.get("Email")), 190),
        "account_status": "Inactive" if text(record.get("Status")).lower() in {"inactive", "in active"} else "Active",
        "employment_status": cut(clean(record.get("EmployeeStatus")) or "Permanent", 30),
        "country": cut(clean(record.get("Country")), 60),
        "province": cut(clean(record.get("Province")), 60),
        "city": cut(clean(record.get("City")), 60),
        "area": cut(clean(record.get("Area")), 60),
        "station": cut(clean(record.get("Station")), 120),
        "department_id": department.id if department else None,
        "sub_department": cut(clean(record.get("SubDepartment")), 120),
        "employee_group": cut(clean(record.get("EmployeeGroup")), 120),
        "designation": cut(clean(record.get("Designation")), 160),
        "division": cut(clean(record.get("Division")), 120),
        "grade": cut(clean(record.get("Grade")), 60),
        "joining_date": iso_date(record.get("JoiningDate"))[:20],
        "vendor": cut(clean(record.get("Vendor")), 120),
        "role_name": cut(clean(record.get("RoleTemplate")) or "User", 60),
        "manual_attendance": text(record.get("AllowAttendanceFromMobile")).lower() == "yes",
        "web_attendance": text(record.get("AllowAttendanceFromWeb")).lower() == "yes",
        "reports_to": cut(clean(record.get("EmployeeReportsTo")), 160),  # a code for now; resolved below
        "birthday": iso_date(record.get("DateOfBirth"), past=True)[:20],
        "profile": profile or None,
    }
    return values, profile, new_departments


def import_employees(db: Session, rows: list[list]) -> dict[str, int]:
    header = [text(cell) for cell in rows[0]]
    records = [dict(zip(header, row)) for row in rows[1:] if any(cell not in (None, "") for cell in row)]
    departments = {d.name.lower(): d for d in db.scalars(select(Department))}
    existing = {e.code: e for e in db.scalars(select(Employee))}
    created = updated = new_departments = 0

    for record in records:
        code = text(record.get("EmployeeCode"))
        if not code:
            continue
        values, profile, made = employee_fields(db, record, departments, code)
        new_departments += made

        employee = existing.get(code)
        if employee:
            # Keep what the app itself stored in the profile (documents, assets, flags, ...).
            values["profile"] = {**(employee.profile or {}), **profile} or None
            for key, value in values.items():
                setattr(employee, key, value)
            updated += 1
        else:
            employee = Employee(code=cut(code, 30), **values)
            db.add(employee)
            existing[code] = employee
            created += 1
    db.flush()

    # EmployeeReportsTo is an employee code; store the manager's name where it resolves.
    names = {e.code: f"{e.name} ({e.code})" for e in db.scalars(select(Employee))}  # "Name (code)": names alone are not unique
    resolved = 0
    for employee in existing.values():
        if employee.reports_to in names:
            employee.reports_to = names[employee.reports_to]
            resolved += 1

    constants = fill_constants(db, records)
    return {"employees created": created, "employees updated": updated, "departments created": new_departments,
            "reports-to resolved": resolved, "constant rows added": constants}


def fill_constants(db: Session, records: list[dict]) -> int:
    added = 0

    def add(constant: str, cells: list, status: str = "") -> None:
        nonlocal added
        screen = f"constant-{constant}"
        known = known_names.setdefault(screen, {
            text(rec.cells[0]).lower() for rec in db.scalars(select(ListRecord).where(ListRecord.screen == screen, ListRecord.is_deleted.is_(False)))})
        key = text(cells[0]).lower()
        if key and key not in known:
            db.add(ListRecord(screen=screen, cells=cells, status=status, created_by="Import"))
            known.add(key)
            added += 1

    known_names: dict[str, set[str]] = {}
    for constant, (column, build) in CONSTANT_SOURCES.items():
        for record in records:
            value = clean(record.get(column))
            if value:
                add(constant, build(value, record))
    for record in records:
        status = clean(record.get("EmployeeStatus"))
        if status:
            add("employee-status", [status, "Yes" if status.lower() == "permanent" else "No", "Yes" if status.lower() == "contractual" else "No"])
        sub = clean(record.get("SubDepartment"))
        department = clean(record.get("Department"))
        if sub and department:
            add("sub-department", [sub, department, "", ""], "Active")
        area, country, province, city = (clean(record.get(c)) for c in ("Area", "Country", "Province", "City"))
        if area and country and province and city:
            add("area", [area, country, province, city])
    return added


# ---------------------------------------------------------------------------------------------------------------
# leave quota / balance / schedule


def employee_index(db: Session) -> dict[str, int]:
    return {code: employee_id for code, employee_id in db.execute(select(Employee.code, Employee.id))}


def import_leave_quota(db: Session, rows: list[list]) -> dict[str, int]:
    year_row = next((text(c) for row in rows[:6] for c in row if text(c).lower().startswith("year")), "")
    year = int(re.search(r"\d{4}", year_row).group()) if re.search(r"\d{4}", year_row) else 0
    start = header_at(rows, "S#")
    header = [text(c) for c in rows[start]]
    col = {name: header.index(name) for name in header if name}
    source = f"leave-quota:{year}"
    ids = employee_index(db)
    db.execute(delete(LeaveQuota).where(LeaveQuota.source == source))
    count = unresolved = 0
    for row in rows[start + 1:]:
        code = text(row[col["EmployeeCode"]])
        if not code:
            continue
        unresolved += code not in ids
        db.add(LeaveQuota(
            employee_code=cut(code, 30), employee_id=ids.get(code), employee_name=cut(text(row[col["EmployeeName"]]), 160),
            station=cut(text(row[col["StationName"]]), 120), department=cut(text(row[col["DepartmentName"]]), 120),
            employee_group=cut(text(row[col["EmployeeGroup"]]), 120), designation=cut(text(row[col["DesignationName"]]), 160),
            source=source, leave_type=cut(text(row[col["LeaveType"]]), 60),
            quota_start=parse_date(row[col["QuotaStartDate"]]), quota_end=parse_date(row[col["QuotaEndDate"]]),
            compensatory=number(row[col["CompensatoryLeave"]]), allowed=number(row[col["Allowed"]]),
            carried_over=number(row[col["CarriedOver"]]), taken=number(row[col["Taken"]]),
            club_sandwich=number(row[col["Club/Sandwich"]]), penalty=number(row[col["LeavePenalty"]]),
            pending=number(row[col["LeavePending"]]), remaining=number(row[col["RemainingLeaves"]]),
        ))
        count += 1
    return {"leave quota rows": count, "quota rows without an employee record": unresolved}


def import_leave_balance(db: Session, rows: list[list]) -> dict[str, int]:
    period = next((text(c) for row in rows[:6] for c in row if text(c).lower().startswith("for ")), "")
    match = re.search(r"([A-Za-z]+)\W+(\d{4})", period)
    if not match or match.group(1) not in MONTHS:
        raise ValueError("Could not read the report month")
    month, year = MONTHS[match.group(1)], int(match.group(2))
    start = header_at(rows, "S#")
    header = [text(c) for c in rows[start]]
    col = {name: header.index(name) for name in header if name}
    figure_columns = [name for name in header[col["Designation"] + 1:] if name]
    source = f"leave-balance:{year}-{month:02d}"
    ids = employee_index(db)
    db.execute(delete(LeaveBalance).where(LeaveBalance.source == source))
    count = unresolved = 0
    for row in rows[start + 1:]:
        label = text(row[col["EmployeeName"]])
        found = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", label)
        if not found:
            continue
        name, code = found.group(1).strip(), found.group(2).strip()
        unresolved += code not in ids
        db.add(LeaveBalance(
            employee_code=cut(code, 30), employee_id=ids.get(code), employee_name=cut(name, 160),
            station=cut(text(row[col["Station"]]), 120), department=cut(text(row[col["Department"]]), 120),
            employee_group=cut(text(row[col["Employee Group"]]), 120), grade=cut(clean(row[col["Employee Grade"]]), 60),
            designation=cut(text(row[col["Designation"]]), 160), source=source, period_year=year, period_month=month,
            figures={name_: float(number(row[col[name_]])) for name_ in figure_columns},
        ))
        count += 1
    return {"leave balance rows": count, "balance rows without an employee record": unresolved}


def import_work_schedule(db: Session, rows: list[list]) -> dict[str, int]:
    start = header_at(rows, "S#")
    header = [text(c) for c in rows[start]]
    col = {name: header.index(name) for name in header if name}
    ids = employee_index(db)
    sources: set[str] = set()
    parsed = []
    for row in rows[start + 1:]:
        code = text(row[col["EmployeeCode"]])
        month_name, year_text = text(row[col["Month"]]), text(row[col["Year"]])
        if not code or month_name not in MONTHS or not year_text.isdigit():
            continue
        month, year = MONTHS[month_name], int(year_text)
        source = f"work-schedule:{year}-{month:02d}"
        sources.add(source)
        parsed.append((code, month, year, source, row))
    for source in sources:
        db.execute(delete(WorkSchedule).where(WorkSchedule.source == source))
    # A schedule named after its hours ("09:00 PM - 06:00 AM") is a shift too: make sure the Shift Plan has it and that the month has a schedule of that name.
    from app.services import report_import
    names = {cut(text(row[col["ScheduleName"]]), 120) for *_rest, row in parsed}
    shift_of = report_import.shifts_for_schedules(db, {name for name in names if name})
    used = {(cut(text(row[col["ScheduleName"]]), 120), year, month) for _code, month, year, _source, row in parsed}
    created = sum(report_import.ensure_month_schedule(db, name, year, month, shift_of[name], "Work Schedule import") for name, year, month in sorted(used) if name in shift_of)
    # An employee already planned day by day (from an attendance report) keeps that plan while it works the sheet's shift; when it does not, the sheet wins.
    from app.models import ScheduleTemplate, ShiftOverride

    templates = {(t.name, t.year, t.month): t.days or {} for t in db.scalars(select(ScheduleTemplate))}
    planned = {(w.employee_id, w.year, w.month): w for w in db.scalars(select(WorkSchedule).where(WorkSchedule.employee_id.is_not(None)))}
    unresolved = kept = replaced = 0
    for code, month, year, source, row in parsed:
        unresolved += code not in ids
        name = cut(text(row[col["ScheduleName"]]), 120)
        existing = planned.get((ids.get(code), year, month))
        if existing is not None:
            worked = {shift for shift in templates.get((existing.schedule_name, year, month), {}).values() if shift != "OFF"}
            if name not in shift_of or shift_of[name] in worked:
                kept += 1
                continue
            # The days the old plan set one by one stay as they were (a shift per day), so the sheet's schedule does not move days an attendance report fixed.
            fresh = report_import.month_days(year, month, shift_of[name])
            for day_text, old in templates.get((existing.schedule_name, year, month), {}).items():
                if old != fresh.get(day_text) and ids.get(code):
                    day = date(year, month, int(day_text))
                    if not db.scalar(select(ShiftOverride).where(ShiftOverride.employee_id == ids[code], ShiftOverride.day == day)):
                        db.add(ShiftOverride(employee_id=ids[code], day=day, shift=old, modified_by="Work Schedule import"))
            db.delete(existing)
            replaced += 1
        db.add(WorkSchedule(
            employee_code=cut(code, 30), employee_id=ids.get(code), employee_name=cut(text(row[col["EmployeeName"]]), 160),
            station=cut(text(row[col["Station"]]), 120), department=cut(text(row[col["Department"]]), 120),
            employee_group=cut(text(row[col["Group"]]), 120), designation=cut(text(row[col["DesignationName"]]), 160),
            source=source, schedule_name=name, month=month, year=year,
        ))
    return {"work schedule rows": len(parsed) - kept, "schedule rows without an employee record": unresolved,
            "employees kept on their day-by-day plan": kept, "plans replaced by the sheet": replaced, "schedules added": created, "shifts matched": len(shift_of)}


HANDLERS = {
    "employees": import_employees,
    "leave-quota": import_leave_quota,
    "leave-balance": import_leave_balance,
    "work-schedule": import_work_schedule,
}
# Employees first, so the report-style files can link to them.
ORDER = ["employees", "leave-quota", "leave-balance", "work-schedule"]


def _report_handler(kind: str):
    """The payroll and attendance report imports live in report_import (loaded on use: it builds on the helpers above)."""
    def run(db: Session, rows: list[list]):
        from app.services import report_import
        return report_import.HANDLERS[kind](db, rows)
    return run


REPORT_KINDS = ["shift-list", "employer-banks", "employee-bank-details", "bank-codes", "payroll-summary", "salary-sheet", "salary-change", "attendance-detail", "payroll-comparison"]
HANDLERS.update({kind: _report_handler(kind) for kind in REPORT_KINDS})
ORDER.extend(REPORT_KINDS)




# ---------------------------------------------------------------------------------------------------------------
# export

EMPLOYEE_HEADERS = [
    "EmployeeCode", "PunchCode", "FirstName", "LastName", "FatherName", "MobileNo", "Email", "EmployeeReportsTo",
    "AllowAttendanceFromMobile", "AllowAttendanceFromWeb", "RoleTemplate", "AllowEmployeeLogin", "MaritalStatus", "Gender",
    "DateOfBirth", "PlaceOfBirth", "CnicNo", "CnicExpiryDate", "CnicIssuanceDate", "EmiratesID", "EmiratesIDIssuanceDate",
    "EmiratesIDExpiryDate", "Religion", "Address", "State", "AccountNo", "AccountTitle", "Bank", "BranchCode", "Country",
    "Province", "City", "Area", "Vendor", "ZipCode", "EmergencyContactPerson", "RelationShip", "RelativeMobileNo", "FamilyCode",
    "EobiRegistrationNo", "EobiEntryDate", "SocialSecurityNo", "PassportNo", "PassportIssuanceDate", "PassportExpiryDate",
    "VisaNo", "VisaIssuanceDate", "VisaExpiryDate", "InsuranceTitle", "HealthInsurancePolicyNumber",
    "HealthInsurancePolicyIssuanceDate", "HealthInsurancePolicyExpiryDate", "NTNNo", "Note", "Station", "Department", "SubDepartment",
    "Designation", "Division", "Grade", "EmployeeStatus", "EmployeeGroup", "CostCenter", "Region", "GLClass", "JoiningDate",
    "ConfirmationDate", "ExpectedConfirmationDays", "ContractStartDate", "ContractEndDate", "ResignDate", "LeavingDate",
    "LeavingReason", "Status", "Nationality",
]


def split_name(employee: Employee) -> tuple[str, str]:
    profile = employee.profile or {}
    if "FirstName" in profile or "LastName" in profile:
        return profile.get("FirstName", ""), profile.get("LastName", "")
    first, _, last = employee.name.partition(" ")
    return first, last


def manager_code(label: str, code_by_name: dict[str, str]) -> str:
    """The template wants the manager's code; ``reports_to`` holds "Name (code)" (or an older bare name)."""
    found = re.search(r"\(([^()]+)\)\s*$", label or "")
    return found.group(1).strip() if found else code_by_name.get(label, label)


def employee_row(employee: Employee, code_by_name: dict[str, str]) -> list[str]:
    profile = employee.profile or {}
    first, last = split_name(employee)
    own = {
        "EmployeeCode": employee.code, "PunchCode": employee.punch, "FirstName": first, "LastName": last,
        "Email": employee.username, "EmployeeReportsTo": manager_code(employee.reports_to, code_by_name),
        "AllowAttendanceFromMobile": "Yes" if employee.manual_attendance else "No",
        "AllowAttendanceFromWeb": "Yes" if employee.web_attendance else "No", "RoleTemplate": employee.role_name,
        "DateOfBirth": employee.birthday, "CnicNo": employee.cnic, "EmiratesID": employee.emirates_id, "Country": employee.country,
        "Province": employee.province, "City": employee.city, "Area": employee.area, "Vendor": employee.vendor,
        "Station": employee.station, "Department": employee.department.name if employee.department else "",
        "SubDepartment": employee.sub_department, "Designation": employee.designation, "Division": employee.division,
        "Grade": employee.grade, "EmployeeStatus": employee.employment_status, "EmployeeGroup": employee.employee_group,
        "JoiningDate": employee.joining_date, "Status": "Active" if employee.account_status == "Active" else "InActive",
    }
    return [str(own[h]) if h in own else str(profile.get(h, "")) for h in EMPLOYEE_HEADERS]


def employees_workbook(employees: list[Employee], code_by_name: dict[str, str]) -> bytes:
    """An .xlsx in the employee template layout (the file the import accepts), one sheet, headers in row 1."""
    from io import BytesIO

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "EmployeeTemplate"
    sheet.append(EMPLOYEE_HEADERS)
    for employee in employees:
        sheet.append(employee_row(employee, code_by_name))
    safe_zip.no_formulas(sheet)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------------------------------------------
# the other employee workbooks: Employee Specific, Rehire, Assets, Dependants, Education, Work History

# template column -> Employee attribute, for the columns a "specific" or "rehire" row may change one at a time
PARTIAL_COLUMNS = {
    "PunchCode": "punch", "Email": "username", "EmployeeReportsTo": "reports_to", "AllowAttendanceFromMobile": "manual_attendance", "AllowAttendanceFromWeb": "web_attendance",
    "RoleTemplate": "role_name", "DateOfBirth": "birthday", "CnicNo": "cnic", "EmiratesID": "emirates_id", "Country": "country", "Province": "province", "City": "city", "Area": "area",
    "Vendor": "vendor", "Station": "station", "SubDepartment": "sub_department", "Designation": "designation", "Division": "division", "Grade": "grade", "EmployeeStatus": "employment_status",
    "EmployeeGroup": "employee_group", "JoiningDate": "joining_date", "Status": "account_status",
}


class Report:
    """What an upload did: counts plus the first few reasons rows were skipped."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.problems: list[str] = []

    def count(self, label: str, by: int = 1) -> None:
        self.counts[label] = self.counts.get(label, 0) + by

    def skip(self, line: int, why: str) -> None:
        self.count("rows skipped")
        if len(self.problems) < 30:
            self.problems.append(f"Row {line}: {why}")

    def result(self) -> dict:
        return {**self.counts, "problems": self.problems}


def table_records(table: list[list]) -> list[tuple[int, dict]]:
    """(sheet line number, row as a dict by header name) for every non-blank row below the header."""
    header = [text(cell) for cell in table[0]]
    return [(line, dict(zip(header, row))) for line, row in enumerate(table[1:], start=2) if any(text(cell) for cell in row)]


def _show(value: str) -> str:
    """A stored day for the profile tables, which show dd-Mon-yyyy."""
    day = parse_date(value)
    return day.strftime("%d-%b-%Y") if day else value


def _apply_given(db: Session, employee: Employee, record: dict, departments: dict[str, Department]) -> int:
    """Set only what the row filled in; blank cells leave the employee as it is. Returns departments created."""
    values, profile, made = employee_fields(db, record, departments, employee.code)
    first, last = clean(record.get("FirstName")), clean(record.get("LastName"))
    kept_first, kept_last = split_name(employee)  # read before the profile changes: a sheet with only First Name keeps the Last Name
    for column, attr in PARTIAL_COLUMNS.items():
        if clean(record.get(column)):
            setattr(employee, attr, values[attr])
    if clean(record.get("Department")):
        employee.department_id = values["department_id"]
    if first or last:
        employee.name = cut(f"{first or kept_first} {last or kept_last}".strip(), 160)
    if profile:
        employee.profile = {**(employee.profile or {}), **profile}
    return made


def _departments(db: Session) -> dict[str, Department]:
    return {d.name.lower(): d for d in db.scalars(select(Department))}


def import_specific(db: Session, table: list[list]) -> dict:
    """Employee Specific: update some columns of existing employees (matched by EmployeeCode), leaving the rest alone."""
    report, departments = Report(), _departments(db)
    existing = {e.code: e for e in db.scalars(select(Employee))}
    touched: list[tuple[Employee, dict]] = []
    for line, record in table_records(table):
        employee = existing.get(text(record.get("EmployeeCode")))
        if not employee:
            report.skip(line, f"employee {text(record.get('EmployeeCode')) or '(blank)'} not found")
            continue
        _apply_given(db, employee, record, departments)
        touched.append((employee, record))
        report.count("employees updated")
    # EmployeeReportsTo is an employee code: store the manager as "Name (code)", as the Employees upload does.
    names = {e.code: f"{e.name} ({e.code})" for e in existing.values()}
    for employee, record in touched:
        if clean(record.get("EmployeeReportsTo")) and employee.reports_to in names:
            employee.reports_to = names[employee.reports_to]
    added = fill_constants(db, [record for _, record in touched])  # a new Designation, Grade ... also joins its list
    if added:
        report.count("constant rows added", added)
    return report.result()


def import_rehire(db: Session, table: list[list]) -> dict:
    """Rehire: a former employee found by CNIC comes back as a new record with a new employee code (the old record stays as history),
    with the row's details applied on top and a new joining date."""
    report, departments = Report(), _departments(db)
    people = list(db.scalars(select(Employee).where(Employee.cnic != "")))
    for line, record in table_records(table):
        cnic = clean(record.get("CnicNo"))
        matches = [e for e in people if e.cnic == cnic]
        if not cnic or not matches:
            report.skip(line, f"no former employee with CNIC {cnic or '(blank)'}")
            continue
        employee = next((e for e in matches if e.account_status != "Active" and not (e.profile or {}).get("_rehiredAs")), None)
        if employee is None:
            report.skip(line, f"{matches[0].name} ({matches[0].code}) is still active or was already rehired")
            continue
        try:
            new = rehire_service.rehire(db, employee, {})
        except ValueError as problem:
            report.skip(line, str(problem))
            continue
        _apply_given(db, new, record, departments)
        report.count("employees rehired")
    return report.result()


def _by_code(db: Session) -> dict[str, Employee]:
    return {e.code: e for e in db.scalars(select(Employee))}


def _append_rows(db: Session, table: list[list], key: str, build, same, label: str) -> dict:
    """Add one profile-table row per sheet row (assets, education, work history) unless the employee already has that row."""
    report, people = Report(), _by_code(db)
    for line, record in table_records(table):
        employee = people.get(text(record.get("EmployeeCode")))
        if not employee:
            report.skip(line, f"employee {text(record.get('EmployeeCode')) or '(blank)'} not found")
            continue
        row = build(record)
        profile = dict(employee.profile or {})
        current = list(profile.get(key) or [])
        if any(same(old, row) for old in current):
            report.skip(line, "already recorded")
            continue
        profile[key] = [*current, row]
        employee.profile = profile
        report.count(label)
    return report.result()


def import_assets(db: Session, table: list[list]) -> dict:
    build = lambda r: {  # noqa: E731
        "title": clean(r.get("Title")), "category": clean(r.get("AssetCategory")), "type": clean(r.get("AssetType")), "refNo": clean(r.get("RefNo")), "serialNo": clean(r.get("SerialNo")),
        "inPossession": "No" if text(r.get("InPossession")).lower() in ("no", "n", "false", "0") else "Yes", "checkIn": _show(clean(r.get("CheckInDate"))),
        "checkOut": _show(clean(r.get("CheckOutDate"))), "description": clean(r.get("Description")),
    }
    return _append_rows(db, table, "_assets", build, lambda a, b: (a.get("title"), a.get("refNo"), a.get("serialNo")) == (b["title"], b["refNo"], b["serialNo"]), "assets added")


def import_education(db: Session, table: list[list]) -> dict:
    build = lambda r: {  # noqa: E731
        "qualification": clean(r.get("QualificationType")), "institute": clean(r.get("InstituteName")) or clean(r.get("OtherInstituteName")),
        "field": clean(r.get("FieldOfStudy")) or clean(r.get("OtherFieldOfStudy")), "grade": clean(r.get("GradeCGPA")), "from": _show(clean(r.get("DateFrom"))), "to": _show(clean(r.get("DateTo"))),
        "majors": clean(r.get("Majors")), "description": clean(r.get("Description")),
    }
    return _append_rows(db, table, "_education", build, lambda a, b: (a.get("qualification"), a.get("institute"), a.get("from")) == (b["qualification"], b["institute"], b["from"]), "education rows added")


def import_history(db: Session, table: list[list]) -> dict:
    build = lambda r: {  # noqa: E731
        "organization": clean(r.get("Organization")), "designation": clean(r.get("Designation")) or clean(r.get("OtherDesignation")), "jobField": clean(r.get("JobField")) or clean(r.get("OtherJobField")),
        "currentlyWorking": "Yes" if text(r.get("CurrentlyWorking")).lower() in ("yes", "y", "true", "1") else "No", "start": _show(clean(r.get("StartDate"))), "end": _show(clean(r.get("EndDate"))),
        "salary": clean(r.get("Salary")), "reason": clean(r.get("ReasonForLeaving")), "description": clean(r.get("Description")),
    }
    return _append_rows(db, table, "_work_history", build, lambda a, b: (a.get("organization"), a.get("designation"), a.get("start")) == (b["organization"], b["designation"], b["start"]), "experience rows added")


def import_dependants(db: Session, table: list[list]) -> dict:
    """Dependants live in the generic record store, one screen per employee: [ref, name, relation, CNIC, birth date, marital status, handicap, nominee]."""
    report, people = Report(), _by_code(db)
    for line, record in table_records(table):
        employee = people.get(text(record.get("EmployeeCode")))
        name, relation = clean(record.get("DependentName")), clean(record.get("Relation"))
        if not employee:
            report.skip(line, f"employee {text(record.get('EmployeeCode')) or '(blank)'} not found")
            continue
        if not name or not relation:
            report.skip(line, "the dependant's name and relation are required")
            continue
        screen = f"employee-dependants-{employee.id}"
        rows = list(db.scalars(select(ListRecord).where(ListRecord.screen == screen, ListRecord.is_deleted.is_(False))))
        if any(str(r.cells[1]).lower() == name.lower() and str(r.cells[2]).lower() == relation.lower() for r in rows if isinstance(r.cells, list) and len(r.cells) > 2):
            report.skip(line, f"{name} is already recorded")
            continue
        marital = clean(record.get("MaritalStatus"))
        cells = [clean(record.get("RefNo")) or str(len(rows) + 1), name, relation, clean(record.get("CnicNo")), iso_date(record.get("DateOFBirth"), past=True), marital if marital in ("Single", "Married") else "Single", "No",
                 "Yes" if text(record.get("Nominee")).lower() in ("yes", "y", "true", "1") else "No"]
        db.add(ListRecord(screen=screen, cells=cells, status="", created_by="Import"))
        report.count("dependants added")
    return report.result()


# kind -> (importer, template key)
KINDS = {
    "specific": (import_specific, "employee-specific"), "rehire": (import_rehire, "rehire"), "assets": (import_assets, "employee-asset"),
    "dependants": (import_dependants, "employee-dependant"), "education": (import_education, "employee-education"), "history": (import_history, "employee-work-history"),
}

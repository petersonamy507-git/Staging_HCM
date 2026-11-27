"""Reports: hr (providers added after the first report engine in reports.py; each registers with @report and replaces an earlier provider of the same id).

Department Header Count, Employee Academics, Employee Asset Report, Employee Card, Employee History, Employee Location, Employee Matrix,
Employee Profile, Employee Role Report and a note on Employee Utilization. Nothing here invents rows: what the application does not store
(education, assets, documents, GPS of a mobile) is said so in `note`.
"""

from __future__ import annotations

import calendar
import json
import re
from collections import defaultdict
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import select

from app.core.permissions import GROUPS, VERBS
from app.models import AuditLog, Employee, EmployeePermission, SettingValue
from app.services import access
from app.services import leave as leave_service
from app.services import reports as base
from app.services.reports import Ctx, Result, ReportError, dept, fmt, num, numbered, profile, records, report, sort_rows

# Report ids in this module that need the payroll permission (salary data).
PAYROLL_IDS: set[str] = set()

COMPANY = "The Apex Solutions"
MAX_PROFILES = 300
MAX_CARD_PAGES = 400


# ---- shared helpers -------------------------------------------------------------------------------------------------


def _everyone(ctx: Ctx) -> list[Employee]:
    """The employees matching the organisation filters of the form, active or not (headcounts and turnover need the leavers)."""
    from app.api.v1.endpoints.attendance import OrgFilter

    keys = ("country", "province", "city", "area", "vendor", "station", "department", "sub_department", "employee_group", "employee", "division", "grade", "code", "name")
    values = {key: ctx.p[key] for key in keys if key in ctx.p}
    return OrgFilter(**values, status=ctx.p.get("status", ctx.p.get("employee_status", "")), inactive=True).employees(ctx.db)


def _setting(ctx: Ctx, screen: str, field: str) -> str:
    row = ctx.db.scalar(select(SettingValue).where(SettingValue.screen == screen, SettingValue.field == field))
    return (row.value if row else "").strip()


def _company(ctx: Ctx) -> str:
    return _setting(ctx, "org-company", "companyName") or COMPANY


def _exit_dates(ctx: Ctx, employees: list[Employee]) -> tuple[dict[int, date], set[int]]:
    """When each inactive employee left: the approved Employee Exit request, else the imported LeavingDate, else the day the record was last
    modified (the second value lists the employees whose date is that last guess)."""
    known = base._leaving_dates(ctx, employees)
    out: dict[int, date] = {}
    guessed: set[int] = set()
    for e in employees:
        if e.account_status == "Active":
            continue
        if e.id in known:
            out[e.id] = known[e.id]
        elif e.updated_at:
            out[e.id] = e.updated_at.date()
            guessed.add(e.id)
    return out, guessed


def _day(value: str | None) -> date | None:
    return leave_service.parse_day(value)


def _rows(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


# ---- Department Header Count ----------------------------------------------------------------------------------------


@report("departmentheadercount")
def department_headcount(ctx: Ctx) -> Result:
    """Employees per department on each day of the range (one column per day, at most 31): an employee counts from the joining date until the day
    before they left. A row `--` holds the employees who have no department; the note names them."""
    start = ctx.day("from_date") or ctx.today
    end = ctx.day("to_date") or start
    if end < start:
        raise ReportError("To Date cannot be before From Date.")
    days = [date.fromordinal(n) for n in range(start.toordinal(), min(end.toordinal(), start.toordinal() + 30) + 1)]
    people = _everyone(ctx)
    exits, guessed = _exit_dates(ctx, people)
    joined = {e.id: _day(e.joining_date) or date.min for e in people}
    groups: dict[str, list[Employee]] = defaultdict(list)
    for e in people:
        groups[dept(e) or "--"].append(e)
    rows = []
    for name in sorted(groups, key=lambda n: (n == "--", n)):
        members = groups[name]
        rows.append([name, *[str(sum(1 for e in members if joined[e.id] <= day and (e.id not in exits or day < exits[e.id]))) for day in days]])
    note = []
    if end.toordinal() - start.toordinal() > 30:
        note.append("Only the first 31 days of the range are shown.")
    nobody = [e for e in people if e.account_status == "Active" and not e.department_id]
    if nobody:
        note.append(f"{len(nobody)} active employee{'s have' if len(nobody) != 1 else ' has'} no department (row --): " + ", ".join(f"{e.name} ({e.code})" for e in nobody) + ". Choose a department in Employee List > Edit.")
    if guessed:
        note.append(f"{len(guessed)} former employees have no leaving date; the day their record was last changed is used for them.")
    return Result("Department Header Count", ["S#", "Department Name", *[d.strftime("%d/%b/%Y (%A)") for d in days]], numbered(rows), note=" ".join(note))


# ---- Employee Academics and Assets ----------------------------------------------------------------------------------


@report("employeeacademics")
def employee_academics(ctx: Ctx) -> Result:
    """One row per education entry of each employee (Employee > Edit > Education, or the Education import)."""
    rows = []
    for e in sort_rows(ctx, ctx.employees):
        for item in _rows((e.profile or {}).get("_education")):
            rows.append([e.code, e.name, str(item.get("institute", "")), str(item.get("qualification", "")), str(item.get("field", "")), str(item.get("grade", "")),
                         str(item.get("from", "")), str(item.get("to", "")), str(item.get("description") or item.get("majors") or "")])
    note = "" if rows else "No education entries are stored for these employees. They are added in Employee > Edit > Education or with the Education import; the FlowHCM export has not been loaded."
    return Result("Employee Academics Report", ["S#", "Employee Code", "Employee Name", "Institute/University", "Qualification Type", "Field Of Study", "Grade/CGPA", "Date From", "Date To", "Summary"], numbered(rows), note=note)


@report("EmployeeAssetReport")
def employee_assets(ctx: Ctx) -> Result:
    """One row per asset of each employee. There are no date filters: every asset is listed; "Show In Possession" / "Show Out Of Possession"
    narrow the list, and with neither ticked everything is shown."""
    possession, category = ctx.get("asset_issuance_type"), ctx.get("asset_type")
    inside, outside = ctx.on("show_in_possession"), ctx.on("show_out_of_possession")
    rows: list[list[str]] = []
    headers: dict[int, str] = {}
    for e in sort_rows(ctx, ctx.employees):
        first = True
        for item in _rows((e.profile or {}).get("_assets")):
            held = str(item.get("inPossession", "Yes")) != "No"
            if (category and item.get("type") != category) or (possession and held != possession.lower().startswith("in")):
                continue
            if (inside or outside) and not ((inside and held) or (outside and not held)):
                continue
            if first and ctx.on("show_grouping_employee_wise"):
                headers[len(rows)] = f"Employee : ({e.code}) {e.name} | Station : {e.station or '--'} | Department : {dept(e) or '--'} | Designation : {e.designation or '--'}"
            first = False
            rows.append([e.station, dept(e), e.employee_group, e.designation, str(item.get("refNo", "")), str(item.get("serialNo", "")), str(item.get("title", "")),
                         str(item.get("category", "")), str(item.get("type", "")), "Yes" if held else "No", str(item.get("checkIn", "")), str(item.get("checkOut", "")), e.code, e.name])
    note = "" if rows else "No assets are stored for these employees. They are added in Employee > Edit > Assets or with the Assets import; the FlowHCM export has not been loaded."
    columns = ["S#", "Station", "Department", "Group", "Designation", "RefNo", "SerialNo", "Title", "Asset Category", "Asset Type", "In Possession", "CheckInDate", "CheckOutDate", "Employee Code", "Employee Name"]
    return Result("Employee Asset Report", columns, numbered(rows), note=note, headers=headers)


# ---- Employee Card --------------------------------------------------------------------------------------------------

# Organization Settings > Card Template: (label, side). The template stores the labels it prints.
CARD_FIELDS: list[tuple[str, str]] = [
    ("Employee Image", "front"), ("Square Image", "front"), ("Round Image", "front"), ("Name", "front"), ("F/H Name", "front"), ("Emp Id", "front"), ("Designation", "front"),
    ("Department", "front"), ("Date Of Joining", "front"), ("CNIC No", "front"), ("Company Name", "back"), ("Sub Department", "back"), ("Station", "back"), ("Vendor Code", "back"),
    ("Vendor Name", "back"), ("Employee Address", "back"), ("Company Address", "back"), *[(f"Custom Field {n}", "back") for n in range(1, 17)], ("Bar Code", "back"),
]
CARD_DEFAULT = ["Name", "F/H Name", "Emp Id", "Designation", "Department", "Date Of Joining", "CNIC No", "Company Name", "Sub Department", "Station", "Employee Address", "Company Address", "Bar Code"]


def _key(label: str) -> str:
    return re.sub(r"[^a-z0-9]", "", label.lower())


def _card_template(ctx: Ctx) -> tuple[str, list[str], bool]:
    """(template name, labels it prints, whether a saved template was found). A template is chosen by name; "Select One" takes the first saved one."""
    saved = []
    for row in records(ctx.db, "org-card-template"):
        cells = row.cells or []
        try:
            fields = json.loads(str(cells[1])).get("fields") if len(cells) > 1 else None
        except (TypeError, ValueError):
            fields = None
        saved.append((str(cells[0]) if cells else "", [str(f) for f in fields] if isinstance(fields, list) else CARD_DEFAULT))
    wanted = ctx.get("template_type")
    chosen = next((item for item in saved if item[0] == wanted), None) if wanted and wanted != "Select One" else None
    chosen = chosen or (saved[0] if saved else None)
    return (chosen[0], chosen[1], True) if chosen else ("Default", CARD_DEFAULT, False)


def _card_value(ctx: Ctx, e: Employee, label: str, company: str) -> str:
    p = e.profile or {}
    if label in ("Employee Image", "Square Image", "Round Image"):
        return "[ Photo ]" if p.get("_photo") else "[ No photo ]"
    custom = re.fullmatch(r"Custom Field (\d+)", label)
    if custom:
        return "--"
    values = {
        "Name": e.name, "F/H Name": profile(e, "FatherName"), "Emp Id": e.code, "Designation": e.designation, "Department": dept(e), "Date Of Joining": base._shown(e.joining_date),
        "CNIC No": e.cnic, "Company Name": company, "Sub Department": e.sub_department, "Station": e.station, "Vendor Code": "", "Vendor Name": e.vendor,
        "Employee Address": profile(e, "Address"), "Company Address": _setting(ctx, "org-company", "address") or _setting(ctx, "org-company", "companyAddress"), "Bar Code": e.code,
    }
    return values.get(label, "") or "--"


@report("employeeCard")
def employee_card(ctx: Ctx) -> Result:
    """ID cards as text: one page per `Cards Per Page` employees, each card in the fields of the chosen Card Template (front fields, then the back
    unless "Show Front Card Only"), plus the blood group when it is known. Printing the picture layout of the template is not possible here."""
    name, labels, found = _card_template(ctx)
    raw = ctx.get("cards_per_page")
    per_page = max(1, min(int(raw) if raw.isdigit() else 1, 8))
    people = sort_rows(ctx, ctx.employees)
    if len(people) > MAX_CARD_PAGES * per_page:
        raise ReportError(f"Too many cards ({len(people)}). Narrow the filters.")
    company = _company(ctx)
    wanted = {_key(label) for label in labels}
    sides = ["front"] if ctx.on("show_front_card_only") else ["front", "back"]
    documents = []
    for at in range(0, len(people), per_page):
        sections: list[dict[str, Any]] = []
        for e in people[at:at + per_page]:
            for side in sides:
                pairs = [[label, _card_value(ctx, e, label, company)] for label, where in CARD_FIELDS if where == side and _key(label) in wanted]
                if side == "front" and profile(e, "BloodGroup"):
                    pairs.append(["Blood Group", profile(e, "BloodGroup")])
                sections.append({"type": "kv", "title": f"{e.name} ({e.code}) - {side.title()} Card", "columns": 2, "pairs": pairs, "style": "grid"})
        documents.append({"title": "Employee Card", "subtitle": f"Template : {name}", "sections": sections})
    note = "" if found else "No Card Template is saved (Organization Settings > Card Template); the default fields are printed."
    return Result("Employee Card", [], [], note=note, documents=documents)


# ---- Employee History -----------------------------------------------------------------------------------------------

HISTORY_TYPES: dict[str, list[str]] = {**base.HISTORY_EXTRAS, "Change In Rehire": ["Change in Rehire"]}


@report("employeehistory")
def employee_history(ctx: Ctx) -> Result:
    """Every change of the chosen employees in the date range, one block per employee with the profile line the original prints, then the changes
    (date, type, from, to) numbered continuously. Tracked changes come from the audit log (they exist from the day tracking started); older history is
    derived from what is stored: Employee OnBoard from the joining date, Change In Salary from approved Salary Change requests (and the Salary Change
    import), Change In Rehire from the rehire links and Change In Status (Active to Inactive) from the leaving date. Without a ticked change type
    everything is listed; a ticked type with no data gives no rows."""
    start, end = ctx.day("from_date"), ctx.day("to_date")
    wanted = {t for label in ctx.extras for t in HISTORY_TYPES.get(label, [])} if ctx.extras else None
    keep = lambda kind: wanted is None or kind in wanted  # noqa: E731
    by_id = {str(e.id): e for e in ctx.employees}
    chosen, designation = ctx.chosen("employee"), ctx.chosen("designation")
    changes: dict[int, list[tuple[datetime, str, str, str, str]]] = defaultdict(list)  # when, shown date, type, from, to
    in_range = lambda when: not ((start and when.date() < start) or (end and when.date() > end))  # noqa: E731

    onboarded: set[int] = set()
    went_inactive: set[int] = set()
    for log in ctx.db.scalars(select(AuditLog).where(AuditLog.resource == "employee").order_by(AuditLog.id)):
        e = by_id.get(log.resource_id)
        if e is None:
            continue
        for item in (log.detail or {}).get("changes") or []:
            if not isinstance(item, dict):
                continue
            kind, old, new = str(item.get("type", "")), str(item.get("from", "--")), str(item.get("to", "--"))
            if kind == "Employee OnBoard":
                onboarded.add(e.id)
            if kind == "Change in Status" and new.lower() == "inactive":
                went_inactive.add(e.id)
            if keep(kind) and in_range(log.created_at):
                changes[e.id].append((log.created_at, log.created_at.strftime("%d-%B-%Y %I:%M:%S %p"), kind, old, new))

    def derived(e: Employee, day: date | None, kind: str, old: str, new: str) -> None:
        if day and keep(kind) and in_range(datetime.combine(day, time.min)):
            changes[e.id].append((datetime.combine(day, time.min), day.strftime("%d-%B-%Y"), kind, old, new))

    leaving = base._leaving_dates(ctx, ctx.employees)
    for e in ctx.employees:
        if e.id not in onboarded:
            derived(e, _day(e.joining_date), "Employee OnBoard", "--", fmt(_day(e.joining_date)))
        if e.account_status != "Active" and e.id not in went_inactive and e.id in leaving:
            derived(e, leaving[e.id], "Change in Status", "Active", "Inactive")

    for row in records(ctx.db, "req:salary-changes"):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        e = by_id.get(str(data.get("employeeId")))
        if e is None or row.status not in ("Approved", "Forcefully Approved"):
            continue
        v = data.get("values") or {}
        old, new = str(v.get("PreviousSalary") or ""), str(v.get("NewSalary") or "")
        derived(e, _day(str(v.get("EffectiveDate") or v.get("Date") or "")), "Change in Salary", num(old) if old else "--", num(new) if new else "--")

    for e in ctx.employees:
        p = e.profile or {}
        link = p.get("_rehireOf") if isinstance(p.get("_rehireOf"), dict) else None
        if link:
            former = ctx.db.get(Employee, link.get("id")) if link.get("id") else None
            again = ((former.profile or {}).get("_rehiredAs") or {}) if former else {}
            derived(e, _day(str(again.get("on") or "")) or _day(e.joining_date), "Change in Rehire", str(link.get("code") or "--"), e.code)
        later = p.get("_rehiredAs") if isinstance(p.get("_rehiredAs"), dict) else None
        if later:
            derived(e, _day(str(later.get("on") or "")), "Change in Rehire", e.code, str(later.get("code") or "--"))

    rows: list[list[str]] = []
    headers: dict[int, str] = {}
    for e in sort_rows(ctx, ctx.employees):
        if not changes.get(e.id) or (chosen and not chosen & {e.name, e.code, f"{e.name} ({e.code})", f"({e.code}) {e.name}"}) or (designation and e.designation not in designation):
            continue
        headers[len(rows)] = (
            f"Employee : ({e.code}) {e.name} | Department : {dept(e)} Department | CNIC/Emirates : {e.cnic or '--'} | Confirmation Date : {base._confirmation(e)} | "
            f"Station : {e.station or '--'} | Status : {e.employment_status} | Email : {e.username or '--'} | Designation : {e.designation or '--'} | "
            f"Group : {e.employee_group or '--'} | Joining Date : {e.joining_date or '--'}"
        )
        for _when, shown, kind, old, new in sorted(changes[e.id], key=lambda c: c[0]):
            rows.append([shown, kind, old, new])
    subtitle = f"From {start.strftime('%d/%b/%Y') if start else '--'} To {end.strftime('%d/%b/%Y') if end else '--'}"
    note = ("Changes saved in this application are recorded from the day tracking started; Employee OnBoard, Change In Salary, Change In Rehire and exits (Change In Status) "
            "before that are derived from joining dates, approved Salary Change requests, rehire links and leaving dates. Former employees without a leaving date and "
            "Blacklist / Whitelist changes have no date and are not listed.")
    return Result("Employee History Report", ["S#", "Date", "Change Type", "From", "To"], numbered(rows), subtitle=subtitle, note=note, headers=headers)


# ---- Employee Location ----------------------------------------------------------------------------------------------


@report("employeelocation")
def employee_location(ctx: Ctx) -> Result:
    """One block per employee: name, station, department, punch code, designation, group and the IP address and mobile id from Geo-Location Restriction,
    then the locations (Location Details) of the employee's station, or of every station when the location has none: area, latitude, longitude, the
    employee's mobile id and the allowed distance (radius). Employees without geo data are listed with `--`."""
    geo: dict[str, list[str]] = {}
    for row in records(ctx.db, "org-employee-geo"):
        cells = [str(c) for c in (row.cells or [])] + [""] * 5
        geo[cells[0]] = cells
    places = [([str(c) for c in (row.cells or [])] + [""] * 5) for row in records(ctx.db, "ipRestriction")]
    rows: list[list[str]] = []
    headers: dict[int, str] = {}
    for e in sort_rows(ctx, ctx.employees):
        cells = geo.get(e.code, [""] * 5)
        ip, mobile = cells[3] or "--", cells[4] or "--"
        headers[len(rows)] = (
            f"Name : {e.name} | Station : {e.station or '--'} | Department : {dept(e) or '--'} | Punch Code : {e.punch or '--'}\n"
            f"Designation : {e.designation or '--'} | Group : {e.employee_group or '--'} | IP Address : {ip} | Mobile Id : {mobile} | Lat/Long(Mobile) : --"
        )
        mine = [p for p in places if not p[4] or p[4] == e.station]
        if not mine:
            rows.append(["--", "--", "--", mobile, "--"])
        for p in mine:
            rows.append([p[0] or "--", p[1] or "--", p[2] or "--", mobile, p[3] or "--"])
    note = "Latitude and longitude of a mobile are not stored, so Lat/Long(Mobile) is --. Distance is the radius of the location."
    return Result("Employee Location Report", ["S#", "Area Name", "Latitude", "Longitude", "Mobile Id", "Distance"], numbered(rows), note=note, headers=headers)


# ---- Employee Matrix ------------------------------------------------------------------------------------------------


@report("employeematrices")
def employee_matrix(ctx: Ctx) -> Result:
    """Headcount movement per year (or per month with "Show TurnOver Ratio Monthly"): Previous Employee is the total at the end of the previous period,
    Total = Previous + New Joinings - Employee Exits, Turnover Rate = Exits / average of Previous and Total. Exits are the inactive employees by the
    approved Employee Exit request, else the imported leaving date, else (when neither exists) the year their record was last modified."""
    people = _everyone(ctx)
    exits, guessed = _exit_dates(ctx, people)
    joins = [(e, _day(e.joining_date)) for e in people]
    undated = sum(1 for _, day in joins if day is None)
    this_year = ctx.today.year
    first = min([d.year for _, d in joins if d] + [d.year for d in exits.values()] + [this_year])
    low, high = int(ctx.get("from_year") or first), int(ctx.get("to_year") or this_year)
    if high < low:
        low, high = high, low
    if high - low > 30:
        raise ReportError("Choose at most 31 years.")
    first = min(first, low)
    monthly = ctx.on("show_turnover_ratio_monthly")
    new: dict[tuple[int, int], int] = defaultdict(int)
    gone: dict[tuple[int, int], int] = defaultdict(int)
    for _, day in joins:
        if day:
            new[(day.year, day.month)] += 1
    for day in exits.values():
        gone[(day.year, day.month)] += 1
    rows: list[list[str]] = []
    total = 0
    for year in range(first, high + 1):
        if monthly:
            periods = [(f"{calendar.month_name[m]} {year}", [(year, m)]) for m in range(1, 13)]
        else:
            periods = [(str(year), [(year, m) for m in range(1, 13)])]
        for label, months in periods:
            joined, left = sum(new[m] for m in months), sum(gone[m] for m in months)
            previous, total = total, total + joined - left
            if year >= low:
                average = (previous + total) / 2
                rows.append([label, str(previous), str(joined), str(total), str(left), f"{(left / average * 100 if average else 0):.2f}%"])
    parts = [f"{len(guessed)} former employees have no leaving date; the year their record was last modified is used for their exit."] if guessed else []
    if undated:
        parts.append(f"{undated} employees have no joining date and are not counted.")
    return Result("Employee Matrix", ["S#", "Year", "Previous Employee", "New Joinings", "Total Employees", "Employee Exits", "Turnover Rate"], numbered(rows), subtitle="Turnover Ratio", note=" ".join(parts))


# ---- Employee Profile -----------------------------------------------------------------------------------------------


def _clean_digits(value: str) -> str:
    return re.sub(r"\D", "", value or "")


def _profile_document(ctx: Ctx, e: Employee, salary: Any, custom: list[str]) -> dict[str, Any]:
    p = e.profile or {}
    t = lambda key: profile(e, key)  # noqa: E731
    shown = lambda key: base._shown(t(key))  # noqa: E731
    details = (salary.details or {}) if salary else {}

    def link(key: str) -> str:
        other = p.get(key) if isinstance(p.get(key), dict) else {}
        return f"{other.get('code')}{' (' + str(other.get('on') or other.get('left')) + ')' if other.get('on') or other.get('left') else ''}" if other.get("code") else ""

    kv = lambda title, pairs, columns=3: {"type": "kv", "title": title, "columns": columns, "pairs": [[a, b or "--"] for a, b in pairs], "style": "grid"}  # noqa: E731
    sections: list[dict[str, Any]] = [
        kv("General Information", [("Employee Code", e.code), ("Punch Code", e.punch), ("First Name", t("FirstName")), ("Last Name", t("LastName")), ("Father Name", t("FatherName")),
                                   ("Email", e.username), ("Manager", e.reports_to), ("Mobile No", t("MobileNo")), ("User Name", e.username)]),
        kv("Additional Information", [("Marital Status", t("MaritalStatus")), ("Gender", t("Gender")), ("Date Of Birth", base._shown(e.birthday)), ("Place Of Birth", t("PlaceOfBirth")),
                                      ("Nationality", t("Nationality")), ("Religion", t("Religion")), ("Address", t("Address")), ("State", t("State")), ("ZipCode", t("ZipCode")),
                                      ("Processing Entity", t("ProcessingEntity")), ("Family Code", t("FamilyCode"))]),
        kv("Government Registration", [("Cnic NO", e.cnic), ("Cnic Issuance Date", shown("CnicIssuanceDate")), ("Cnic Expiry Date", shown("CnicExpiryDate")), ("EOBI Reg No", t("EobiRegistrationNo")),
                                       ("EOBI Entry Date", shown("EobiEntryDate")), ("Social Security No", t("SocialSecurityNo")), ("Passport No", t("PassportNo")),
                                       ("Passport Issuance Date", shown("PassportIssuanceDate")), ("Passport Expiry Date", shown("PassportExpiryDate")), ("Visa No", t("VisaNo")),
                                       ("Visa Issuance Date", shown("VisaIssuanceDate")), ("Visa Expiry Date", shown("VisaExpiryDate")), ("Emirates ID", e.emirates_id),
                                       ("Emirates ID Issuance Date", shown("EmiratesIDIssuanceDate")), ("Emirates ID Expiry Date", shown("EmiratesIDExpiryDate")), ("NTN No", t("NTNNo"))]),
        kv("Bank Information", [("Bank", t("Bank") or str(details.get("bank") or "")), ("Account Title", t("AccountTitle") or str(details.get("accountTitle") or "")),
                                ("Account No", t("AccountNo") or str(details.get("accountNo") or "")), ("Branch Code", t("BranchCode"))]),
        kv("Emergency Contact", [("Emerg C.Person", t("EmergencyContactPerson")), ("Relationship", t("RelationShip")), ("Emerg Number", t("RelativeMobileNo"))]),
        kv("Health Insurance", [("Insurance Title", t("InsuranceTitle")), ("Health Insurance Policy Number", t("HealthInsurancePolicyNumber")),
                                ("Health Insurance Policy Issuance Date", shown("HealthInsurancePolicyIssuanceDate")), ("Health Insurance Policy Expiry Date", shown("HealthInsurancePolicyExpiryDate"))]),
        kv("Company Information", [("Country", e.country), ("Province", e.province), ("City", e.city), ("Area", e.area), ("Station", e.station), ("Department", dept(e)),
                                   ("Sub Department", e.sub_department), ("Employee Group", e.employee_group), ("Division", e.division), ("Grade", e.grade), ("Designation", e.designation),
                                   ("Employee Status", e.employment_status), ("Active/InActive", e.account_status), ("Vendor", e.vendor), ("Region", t("Region")), ("Cost Center", t("CostCenter")),
                                   ("Joining Date", base._shown(e.joining_date)), ("Confirmation Date", shown("ConfirmationDate")), ("Resign Date", shown("ResignDate")),
                                   ("Leaving Date", shown("LeavingDate")), ("Leaving Reason", t("LeavingReason")), ("Previous Employee Code", t("PreviousCode")),
                                   ("Rehired As", link("_rehiredAs")), ("Rehired From", link("_rehireOf"))]),
    ]
    if custom:
        sections.append(kv("Custom Fields", [(name, t(name)) for name in custom]))
    education = [[str(i), str(r.get("institute", "")), str(r.get("qualification", "")), str(r.get("field", "")), str(r.get("grade", "")), str(r.get("from", "")), str(r.get("to", "")), str(r.get("description", ""))]
                 for i, r in enumerate(_rows(p.get("_education")), 1)]
    experience = [[str(i), str(r.get("organization", "")), str(r.get("designation", "")), str(r.get("jobField", "")), str(r.get("start", "")), str(r.get("end", "")), str(r.get("reason", "")), str(r.get("description", ""))]
                  for i, r in enumerate(_rows(p.get("_work_history")), 1)]
    documents = [[str(i), str(r.get("title", "")), str(r.get("type", "")), str(r.get("uploadedBy", "")), str(r.get("uploadedOn", ""))] for i, r in enumerate(_rows(p.get("_documents")), 1)]
    assets = [[str(i), str(r.get("title", "")), str(r.get("category", "")), str(r.get("type", "")), str(r.get("refNo", "")), str(r.get("serialNo", "")), str(r.get("inPossession", "")), str(r.get("checkIn", "")), str(r.get("checkOut", ""))]
              for i, r in enumerate(_rows(p.get("_assets")), 1)]
    sections += [
        {"type": "table", "title": "Academic Qualification", "columns": ["Id", "University/Institute", "Qualification Level", "Field Of Study", "Grade/CGPA", "Date From", "Date To", "Summary"], "rows": education},
        {"type": "table", "title": "Experience", "columns": ["Id", "Organization", "Designation", "Job Field", "Start", "End", "Reason For Leaving", "Summary"], "rows": experience},
        {"type": "table", "title": "Documents", "columns": ["Id", "Title", "Document Type", "Uploaded By", "Uploaded On"], "rows": documents},
        {"type": "table", "title": "Assets", "columns": ["Id", "Title", "Asset Category", "Asset Type", "RefNo", "SerialNo", "In Possession", "CheckInDate", "CheckOutDate"], "rows": assets},
        kv("Salary", [("Payroll Setup", salary.payroll_setup if salary else ""), ("Salary Type", salary.salary_type if salary else ""), ("Payment Method", str(details.get("paymentMethod") or "")),
                      ("Employer Bank", str(details.get("employerBank") or ""))]),
    ]
    return {"title": "Employee Profile", "subtitle": f"{e.name} ({e.code})", "sections": sections}


@report("employeeprofile")
def employee_profile(ctx: Ctx) -> Result:
    """One page per employee with the sections of Employee List > View Employee (general, additional, government registration, bank, emergency, health
    insurance, company, education, experience, documents, assets, salary). The salary amount is left out because this report is not a payroll report.
    Filters Designation, Mobile No, Email, Cnic No and Emirates ID narrow the employees; "Show Custom Fields" adds the Employee List custom fields."""
    from app.models import EmployeeSalary

    designation, mobile, email, cnic, emirates = ctx.chosen("designation"), ctx.get("mobile_no"), ctx.get("email").lower(), ctx.get("cnic_no"), ctx.get("emirates_id")
    people = [e for e in sort_rows(ctx, ctx.employees)
              if (not designation or e.designation in designation) and (not mobile or _clean_digits(mobile) in _clean_digits(profile(e, "MobileNo")))
              and (not email or email in e.username.lower()) and (not cnic or _clean_digits(cnic) in _clean_digits(e.cnic)) and (not emirates or emirates in e.emirates_id)]
    if len(people) > MAX_PROFILES:
        raise ReportError(f"Employee Profile prints one page per employee: choose at most {MAX_PROFILES} (found {len(people)}). Narrow the filters.")
    salaries = {s.employee_id: s for s in ctx.db.scalars(select(EmployeeSalary).where(EmployeeSalary.employee_id.in_([e.id for e in people])))} if people else {}
    custom: list[str] = []
    if ctx.on("show_custom_fields"):
        for row in records(ctx.db, "org-custom-field"):
            cells = [str(c) for c in (row.cells or [])] + [""] * 6
            if cells[0].startswith("Employee -> Employee List") and cells[1]:
                custom.append(cells[1])
    documents = [_profile_document(ctx, e, salaries.get(e.id), custom) for e in people]
    note = "The monthly salary is not printed here (see Payroll > Salary Setup)." + (" Custom field values are not stored per employee, so they show --." if custom else "")
    return Result("Employee Profile", [], [], note=note, documents=documents)


# ---- Employee Role Report -------------------------------------------------------------------------------------------

# Application Modules filter -> the permission resources shown (our permission catalog has no screen-level permissions).
MODULE_RESOURCES: dict[str, tuple[str, ...]] = {
    "Attendance": ("attendance",), "Leave": ("leave",), "Payroll": ("payroll",),
    "Employee": ("employee", "sensitive", "department", "request", "letter"), "Organization": ("record", "setting", "staffing", "announcement", "poll"),
    "Employee Separation": ("request",),
}
# Modules that follow a single permission instead of a resource: (column, permission).
MODULE_SINGLES: dict[str, tuple[tuple[str, str], ...]] = {
    "Reports": (("Reports - HR reports", "approve:attendance"), ("Reports - Payroll reports", "read:payroll")),
    "Dashboard": (("Dashboard - HR dashboards", "approve:attendance"), ("Dashboard - Payroll dashboard", "read:payroll")),
    "Employee Separation": (("Employee Separation - Final settlement", "write:payroll"),),
}


def _effective(ctx: Ctx, employees: list[Employee]) -> dict[int, set[str]]:
    """Each employee's effective permissions; employees without their own grants share one lookup per Role Template."""
    own = set(ctx.db.scalars(select(EmployeePermission.employee_id)))
    by_template: dict[str, set[str]] = {}
    out: dict[int, set[str]] = {}
    for e in employees:
        if e.id in own:
            out[e.id] = access.effective_for_employee(ctx.db, e)
        else:
            if e.role_name not in by_template:
                by_template[e.role_name] = access.template_permissions(ctx.db, e.role_name)
            out[e.id] = by_template[e.role_name]
    return out


@report("employeerolereport")
def employee_roles(ctx: Ctx) -> Result:
    """Who can do what: for the chosen Application Module one Y/N column per permission (resource x View / Add / Edit / Delete / Approve) from the
    employee's Role Template and own grants (full access is Y everywhere)."""
    module = ctx.get("application_modules")
    if not module or module == "Select One":
        raise ReportError("Choose an Application Module.")
    labels = {resource: label for _group, items in GROUPS for resource, label, _text in items}
    columns: list[tuple[str, str]] = [(f"{labels[r]} - {verb_label}", f"{verb}:{r}") for r in MODULE_RESOURCES.get(module, ()) for verb, verb_label in VERBS]
    columns += list(MODULE_SINGLES.get(module, ()))
    if not columns:
        raise ReportError(f"There are no permissions for the module {module}.")
    people = sort_rows(ctx, ctx.employees)
    permissions = _effective(ctx, people)
    rows = []
    for e in people:
        granted = permissions[e.id]
        everything = "*" in granted
        detail = " / ".join(part for part in (e.code, dept(e), e.station, e.sub_department, e.employee_group, e.designation) if part and part != "--")
        rows.append([e.name, detail, e.role_name, "Yes" if e.web_attendance else "No", "Yes" if e.manual_attendance else "No", *["Y" if everything or perm in granted else "N" for _label, perm in columns]])
    note = "Reports and Dashboard follow the HR and payroll permissions; this application has no per-screen permissions." if module in ("Reports", "Dashboard") else ""
    return Result("Employee Role Report", ["S#", "Employee Name", "Detail", "Role Template Name", "Web Attendance", "Mobile Attendance", *[label for label, _perm in columns]], numbered(rows), subtitle=f"Application Module : {module}", note=note)


# ---- Employee Utilization (analysis only) ---------------------------------------------------------------------------


@report("employeeutilization")
def employee_utilization(ctx: Ctx) -> Result:
    """The calculation is unchanged (reports.py): USING counts the employees who have an active login account, NOT USING the rest; this only adds a note."""
    result = base.employee_utilization(ctx)
    result.note = "USING = the employee has an active login account; NOT USING = no active login. Logins, attendance and the date range are not compared."
    return result

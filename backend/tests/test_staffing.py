import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import import_xlsx as importer  # noqa: E402

from app.models import Department, Employee, LeaveBalance, LeaveQuota, User, WorkSchedule  # noqa: E402

EMPLOYEE_HEADER = ["EmployeeCode", "PunchCode", "FirstName", "LastName", "Email", "EmployeeReportsTo", "CnicNo", "Department",
                   "Designation", "Grade", "EmployeeStatus", "Status", "MobileNo", "BankAccountNo"]


def employee_rows():
    return [
        EMPLOYEE_HEADER,
        ["100", "100", "Ada", "Lovelace", "ada@example.com", "", "11111-1111111-1", "Engineering", "Lead", "G1", "Permanent", "Active", "0300", "PK00"],
        ["101", "101", "Bob", "Stone", "bob@example.com", "100", "22222-2222222-2", "Engineering", "Dev", "G2", "Permanent", "InActive", "0301", "PK01"],
    ]


QUOTA_ROWS = [
    ["Leave Quota Report"], ["Year : 2026"],
    ["S#", "EmployeeCode", "EmployeeName", "StationName", "DepartmentName", "EmployeeGroup", "DesignationName", "LeaveType",
     "QuotaStartDate", "QuotaEndDate", "CompensatoryLeave", "Allowed", "CarriedOver", "Taken", "Club/Sandwich", "LeavePenalty",
     "LeavePending", "RemainingLeaves"],
    [1, "100", "Ada Lovelace", "HQ", "Engineering", "Staff", "Lead", "Annual Leave", "01-January-2026", "31-December-2026", 0, 20, 2, 5, 0, 0, 1, 16],
    [2, "999", "Ghost", "HQ", "Engineering", "Staff", "Lead", "Annual Leave", "01-January-2026", "31-December-2026", 0, 10, 0, 0, 0, 0, 0, 10],
]

BALANCE_ROWS = [
    ["Leave Balance Report"], ["For September, 2026"],
    ["S#", "EmployeeName", "Station", "Department", "Employee Group", "Employee Grade", "Designation", "Opening Balance - Annual", "Closing Balance - Annual"],
    [1, "Ada Lovelace    (100)", "HQ", "Engineering", "Staff", "G1", "Lead", 12, 10.5],
]

SCHEDULE_ROWS = [
    ["Work Schedule"],
    ["S#", "EmployeeCode", "EmployeeName", "Station", "Department", "Group", "DesignationName", "ScheduleName", "Month", "Year"],
    [1, "100", "Ada Lovelace", "HQ", "Engineering", "Staff", "Lead", "Day Shift", "September", "2026"],
]


def test_kind_detection():
    assert importer.kind_of(employee_rows()) == "employees"
    assert importer.kind_of(QUOTA_ROWS) == "leave-quota"
    assert importer.kind_of(BALANCE_ROWS) == "leave-balance"
    assert importer.kind_of(SCHEDULE_ROWS) == "work-schedule"
    with pytest.raises(ValueError):
        importer.kind_of([["something else"]])


def test_import_all_kinds_and_rerun_is_idempotent(db):
    for _ in range(2):
        importer.import_employees(db, employee_rows())
        importer.import_leave_quota(db, QUOTA_ROWS)
        importer.import_leave_balance(db, BALANCE_ROWS)
        importer.import_work_schedule(db, SCHEDULE_ROWS)
        db.commit()

    employees = {e.code: e for e in db.query(Employee)}
    assert employees["100"].name == "Ada Lovelace" and employees["100"].account_status == "Active"
    assert employees["101"].account_status == "Inactive"
    assert employees["101"].reports_to == "Ada Lovelace (100)"
    assert employees["100"].profile == {"FirstName": "Ada", "LastName": "Lovelace", "MobileNo": "0300", "BankAccountNo": "PK00"}
    assert db.query(Department).filter_by(name="Engineering").count() == 1
    assert db.query(LeaveQuota).count() == 2 and db.query(LeaveBalance).count() == 1 and db.query(WorkSchedule).count() == 1

    quota = db.query(LeaveQuota).filter_by(employee_code="100").one()
    assert quota.employee_id == employees["100"].id and float(quota.remaining) == 16
    assert db.query(LeaveQuota).filter_by(employee_code="999").one().employee_id is None
    assert db.query(LeaveBalance).one().figures == {"Opening Balance - Annual": 12.0, "Closing Balance - Annual": 10.5}


def test_import_updates_without_losing_other_employees(db):
    db.add(Employee(code="500", name="Keep Me"))
    db.commit()
    importer.import_employees(db, employee_rows())
    db.commit()
    assert db.query(Employee).filter_by(code="500").one().name == "Keep Me"


def test_reports_require_staffing_permission(client, auth, db):
    importer.import_employees(db, employee_rows())
    importer.import_leave_quota(db, QUOTA_ROWS)
    importer.import_leave_balance(db, BALANCE_ROWS)
    importer.import_work_schedule(db, SCHEDULE_ROWS)
    db.commit()
    for role in ("employee", "developer"):
        for path in ("leave-quotas", "leave-balances", "work-schedules"):
            assert client.get(f"/api/v1/{path}", headers=auth(role)).status_code == 403
    assert client.get("/api/v1/leave-quotas").status_code == 401

    hr = auth("hr_admin")
    quotas = client.get("/api/v1/leave-quotas", params={"q": "ada", "year": "2026"}, headers=hr).json()
    assert quotas["total"] == 1 and quotas["items"][0]["employee_code"] == "100"
    assert client.get("/api/v1/leave-quotas", params={"leave_type": "Nope"}, headers=hr).json()["total"] == 0
    balances = client.get("/api/v1/leave-balances", params={"period": "2026-09"}, headers=hr).json()
    assert balances["columns"] == ["Opening Balance - Annual", "Closing Balance - Annual"]
    schedules = client.get("/api/v1/work-schedules", params={"schedule_name": "Day Shift"}, headers=hr).json()
    assert schedules["total"] == 1
    options = client.get("/api/v1/leave-quotas/options", headers=hr).json()
    assert options["periods"] == ["2026"] and options["values"] == ["Annual Leave"]


def test_sensitive_employee_fields_are_hidden_from_other_roles(client, auth, db):
    importer.import_employees(db, employee_rows())
    db.commit()
    ada = db.query(Employee).filter_by(code="100").one()

    hr = client.get(f"/api/v1/employees/{ada.id}", headers=auth("hr_admin")).json()
    assert hr["cnic"] == "11111-1111111-1" and hr["profile"]["BankAccountNo"] == "PK00"
    listed = client.get("/api/v1/employees", params={"q": "Ada"}, headers=auth("hr_admin")).json()["items"][0]
    assert listed["cnic"] == "11111-1111111-1" and listed["profile"] is None  # lists never carry the profile

    for role in ("developer",):  # an employee login only sees their own reporting line (test_org.py)
        seen = client.get(f"/api/v1/employees/{ada.id}", headers=auth(role)).json()
        assert seen["name"] == "Ada Lovelace"
        assert seen["cnic"] == "" and seen["profile"] is None
        assert client.get("/api/v1/employees", params={"q": "Ada"}, headers=auth(role)).json()["items"][0]["cnic"] == ""


def test_editing_an_employee_keeps_the_imported_profile(client, auth, db):
    importer.import_employees(db, employee_rows())
    db.commit()
    ada = db.query(Employee).filter_by(code="100").one()
    body = client.get(f"/api/v1/employees/{ada.id}", headers=auth("hr_admin")).json()
    body["designation"] = "Principal"
    assert client.put(f"/api/v1/employees/{ada.id}", json=body, headers=auth("hr_admin")).status_code == 200
    db.expire_all()
    assert db.get(Employee, ada.id).profile == {"FirstName": "Ada", "LastName": "Lovelace", "MobileNo": "0300", "BankAccountNo": "PK00"}

def _workbook_bytes(rows):
    from io import BytesIO

    import openpyxl

    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


XLSX = ("t.xlsx", None, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def test_flags_and_profile_merge(client, auth, db):
    importer.import_employees(db, employee_rows())
    db.commit()
    ada = db.query(Employee).filter_by(code="100").one()
    hr = auth("hr_admin")
    out = client.patch(f"/api/v1/employees/{ada.id}/flags", json={"watch": "Blacklist", "account_status": "Inactive"}, headers=hr).json()
    assert out["watch"] == "Blacklist" and out["account_status"] == "Inactive"
    # the form saves a profile; keys it does not send (like the flag and imported details) survive
    body = client.get(f"/api/v1/employees/{ada.id}", headers=hr).json()
    body["profile"] = {"Gender": "Female", "_documents": [{"title": "CV"}]}
    saved = client.put(f"/api/v1/employees/{ada.id}", json=body, headers=hr).json()
    assert saved["watch"] == "Blacklist" and saved["has_documents"] is True and saved["has_assets"] is False
    stored = client.get(f"/api/v1/employees/{ada.id}", headers=hr).json()["profile"]
    assert stored["Gender"] == "Female" and stored["MobileNo"] == "0300" and stored["_watch"] == "Blacklist"
    assert client.patch(f"/api/v1/employees/{ada.id}/flags", json={"watch": "Nope"}, headers=hr).status_code == 422
    assert client.patch(f"/api/v1/employees/{ada.id}/flags", json={"watch": "Whitelist"}, headers=auth("employee")).status_code == 403


def test_export_then_import_round_trips(client, auth, db):
    importer.import_employees(db, employee_rows())
    db.commit()
    hr = auth("hr_admin")
    assert client.get("/api/v1/employees/export", headers=auth("employee")).status_code == 403
    assert client.get("/api/v1/employees/export", headers=auth("developer")).status_code == 403
    exported = client.get("/api/v1/employees/export", headers=hr)
    assert exported.status_code == 200
    db.query(Employee).filter_by(code="101").one().designation = "Changed"
    db.commit()
    result = client.post("/api/v1/employees/import", files={"file": ("EmployeeTemplate.xlsx", exported.content, XLSX[2])}, headers=hr)
    assert result.status_code == 200, result.text
    assert result.json()["employees updated"] == 4 and result.json()["employees created"] == 0
    db.expire_all()
    assert db.query(Employee).filter_by(code="101").one().designation == "Dev"
    assert db.query(Employee).filter_by(code="101").one().reports_to == "Ada Lovelace (100)"


def test_import_rejects_other_files_and_roles(client, auth):
    hr = auth("hr_admin")
    bad = client.post("/api/v1/employees/import", files={"file": ("x.xlsx", _workbook_bytes([["a", "b"], [1, 2]]), XLSX[2])}, headers=hr)
    assert bad.status_code == 422
    assert client.post("/api/v1/employees/import", files={"file": ("x.xlsx", b"not a workbook", XLSX[2])}, headers=hr).status_code == 422
    good = _workbook_bytes(employee_rows())
    assert client.post("/api/v1/employees/import", files={"file": ("x.xlsx", good, XLSX[2])}, headers=auth("employee")).status_code == 403


def test_password_link_flow(client, auth, db):
    importer.import_employees(db, employee_rows())
    db.commit()
    ada = db.query(Employee).filter_by(code="100").one()
    hr = auth("hr_admin")
    links = client.post("/api/v1/employees/password-links", json={"employee_ids": [ada.id]}, headers=hr).json()
    assert len(links) == 1 and links[0]["email"] == "ada@example.com"
    token = links[0]["token"]
    # the setup token is not a login token, and the account stays inactive until the password is set
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "ada@example.com", "password": "Sup3rSecret!!"}).status_code == 401
    assert client.post("/api/v1/auth/setup-password", json={"token": token, "new_password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/setup-password", json={"token": token, "new_password": "Sup3rSecret!!"}).status_code == 200
    login = client.post("/api/v1/auth/login", json={"email": "ada@example.com", "password": "Sup3rSecret!!"})
    assert login.status_code == 200
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"}).json()
    assert me["role"] == "employee"
    # single use
    assert client.post("/api/v1/auth/setup-password", json={"token": token, "new_password": "An0therSecret!!"}).status_code == 400
    assert client.post("/api/v1/auth/setup-password", json={"token": "x" * 40, "new_password": "An0therSecret!!"}).status_code == 400
    # only HR may hand out links
    assert client.post("/api/v1/employees/password-links", json={"employee_ids": [ada.id]}, headers=auth("employee")).status_code == 403


def test_password_links_never_reach_privileged_logins(client, auth, db, people):
    admin = db.query(User).filter_by(role="super_admin").one()
    admin.employee_id = people["staff"].id
    people["staff"].username = "boss@example.com"
    for user in db.query(User).filter_by(employee_id=people["staff"].id):
        user.role = "super_admin"
    db.commit()
    reply = client.post("/api/v1/employees/password-links", json={"employee_ids": [people["staff"].id]}, headers=auth("hr_admin"))
    assert reply.status_code == 200 and reply.json() == []


def test_schedule_named_after_its_hours_is_a_shift(db):
    from sqlalchemy import select

    from app.models import ListRecord, ScheduleTemplate

    db.add(ListRecord(screen="catalog-shift", cells=["0900 PM 0600 AM", "0900 PM 0600 AM", "21:00", "06:00", "", "", "No", "Yes", "No"], status="Active"))
    importer.import_employees(db, employee_rows())
    rows = [*SCHEDULE_ROWS[:-1],
            [1, "100", "Ada Lovelace", "HQ", "Engineering", "Staff", "Lead", "09:00 PM - 06:00 AM", "September", "2026"],
            [2, "101", "Bob Stone", "HQ", "Engineering", "Staff", "Dev", "03:00 PM - 11:59 PM", "September", "2026"],
            [3, "999", "Ghost", "HQ", "Engineering", "Staff", "Dev", "Night Shift", "September", "2026"]]
    result = importer.import_work_schedule(db, rows)
    db.commit()
    shifts = {r.cells[0]: r.cells[2:4] for r in db.scalars(select(ListRecord).where(ListRecord.screen == "catalog-shift"))}
    assert shifts["0900 PM 0600 AM"] == ["21:00", "06:00"] and len(shifts) == 2
    assert shifts["03:00 PM - 11:59 PM"] == ["15:00", "23:59"]
    first = db.scalar(select(ScheduleTemplate).where(ScheduleTemplate.name == "09:00 PM - 06:00 AM"))
    assert first.days["1"] == "0900 PM 0600 AM" and first.days["4"] == "0900 PM 0600 AM" and first.days["5"] == "OFF" and first.days["6"] == "OFF" and first.days["7"] == "0900 PM 0600 AM" and len(first.days) == 30
    assert db.scalar(select(ScheduleTemplate).where(ScheduleTemplate.name == "Night Shift")) is None
    assert result["schedules added"] == 2 and result["shifts matched"] == 2
    # a rerun changes nothing, and an employee already planned day by day keeps that plan
    again = importer.import_work_schedule(db, rows)
    db.commit()
    assert again["schedules added"] == 0 and db.query(ScheduleTemplate).count() == 2 and db.query(WorkSchedule).count() == 3


def test_shift_list_schedules_the_current_month(db):
    from datetime import date

    from sqlalchemy import select

    from app.models import ListRecord, ScheduleTemplate
    from app.services import report_import

    importer.import_employees(db, employee_rows())
    rows = [[None], ["S#", "Code", "PunchCode", "EmployeeName", "Station", "Department", "Shifts"],
            [1, "100", "100", "Ada Lovelace", "HQ", "Engineering", "8pm to 5am"], [2, "101", "101", "Bob Stone", "HQ", "Engineering", "wfh"],
            [3, "555", "555", "Ghost", "HQ", "Engineering", "9pm to 6am"]]
    assert importer.kind_of(rows) == "shift-list"
    result = report_import.import_shift_list(db, rows)
    db.commit()
    today = date.today()
    assert result["employees scheduled"] == 1 and result["rows without hours"] == 1 and result["employees not found"] == 1
    schedule = db.query(WorkSchedule).one()
    assert (schedule.schedule_name, schedule.month, schedule.year) == ("08:00 PM - 05:00 AM", today.month, today.year)
    assert db.scalar(select(ListRecord).where(ListRecord.screen == "catalog-shift")).cells[2:4] == ["20:00", "05:00"]
    assert db.scalar(select(ScheduleTemplate).where(ScheduleTemplate.name == "08:00 PM - 05:00 AM")) is not None


def test_sheet_replaces_a_different_shift_but_keeps_the_days_the_old_plan_set(db):
    from sqlalchemy import select

    from app.models import ListRecord, ScheduleTemplate, ShiftOverride

    for name, begin, end in (("0900 PM 0600 AM", "21:00", "06:00"), ("0800 PM 0500 AM", "20:00", "05:00")):
        db.add(ListRecord(screen="catalog-shift", cells=[name, name, begin, end, "", "", "No", "Yes", "No"], status="Active"))
    importer.import_employees(db, employee_rows())
    ada = db.query(Employee).filter_by(code="100").one()
    days = {str(day): "0900 PM 0600 AM" for day in range(1, 31)}
    days["5"] = "OFF"
    db.add(ScheduleTemplate(name="0900 PM 0600 AM - 1", year=2026, month=9, days=days))
    db.add(WorkSchedule(employee_id=ada.id, employee_code="100", employee_name="Ada", source="attendance-detail:2026-09", schedule_name="0900 PM 0600 AM - 1", month=9, year=2026))
    db.commit()
    rows = [*SCHEDULE_ROWS[:-1], [1, "100", "Ada Lovelace", "HQ", "Engineering", "Staff", "Lead", "08:00 PM - 05:00 AM", "September", "2026"]]
    result = importer.import_work_schedule(db, rows)
    db.commit()
    assert result["plans replaced by the sheet"] == 1
    assert db.query(WorkSchedule).one().schedule_name == "08:00 PM - 05:00 AM"
    kept = {o.day.day: o.shift for o in db.scalars(select(ShiftOverride))}
    assert kept[1] == "0900 PM 0600 AM" and kept[6] == "0900 PM 0600 AM" and 5 not in kept  # the old plan worked Sunday the 6th; the 5th is OFF in both plans

"""Excel upload templates and reading uploaded sheets."""

import io
from datetime import date, datetime, time

import openpyxl

from sqlalchemy import select

from app.models import Employee
from app.services import upload_templates as templates
from app.services import xlsx_import


def workbook(rows):
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def parse(client, headers, name, content):
    return client.post("/api/v1/uploads/parse", files={"file": (name, content, "application/octet-stream")}, headers=headers)


def test_every_template_downloads_with_its_columns_and_dropdowns(client, auth, people):
    headers = auth("employee")
    keys = [item["key"] for item in client.get("/api/v1/uploads/templates", headers=headers).json()]
    assert len(keys) == len(templates.template_keys()) == 30
    for key in keys:
        reply = client.get(f"/api/v1/uploads/templates/{key}", headers=headers)
        assert reply.status_code == 200, key
        sheet = openpyxl.load_workbook(io.BytesIO(reply.content)).worksheets[0]
        assert [c.value for c in sheet[1]] == templates.registry()[key]["columns"]
    bonus = openpyxl.load_workbook(io.BytesIO(client.get("/api/v1/uploads/templates/bonus", headers=headers).content)).worksheets[0]
    assert any("Fixed Amount" in (rule.formula1 or "") for rule in bonus.data_validations.dataValidation)
    assert client.get("/api/v1/uploads/templates/nonsense", headers=headers).status_code == 422
    assert client.get("/api/v1/uploads/templates/bonus").status_code == 401


def test_employee_specific_template_keeps_only_the_ticked_fields(client, auth, people):
    headers = auth("employee")
    reply = client.get("/api/v1/uploads/templates/employee-specific", params={"fields": "Bank,AccountNo,Nonsense"}, headers=headers)
    sheet = openpyxl.load_workbook(io.BytesIO(reply.content)).worksheets[0]
    assert [c.value for c in sheet[1]] == ["EmployeeCode", "AccountNo", "Bank"]  # the key column first, then the ticked ones in sheet order
    assert sheet.max_row == 1  # headers only: a sample row left in the sheet would be uploaded as data
    whole = client.get("/api/v1/uploads/templates/employee-specific", headers=headers)
    assert len(openpyxl.load_workbook(io.BytesIO(whole.content)).worksheets[0][1]) == len(templates.registry()["employee-specific"]["columns"])


def test_employee_specific_upload_changes_only_the_fields_that_were_chosen(client, auth, db):
    """Choose fields, download the sample, fill it, upload it: those columns change and nothing else does."""
    boss = Employee(code="B-1", name="Big Boss", cnic="42101-0000000-1")
    worker = Employee(code="W-1", name="Wasim Khan", cnic="42101-1111111-1", designation="Analyst", station="NTP INV", reports_to="Old Manager (X-9)",
                      profile={"MobileNo": "0300-1111111", "Bank": "HBL", "AccountNo": "111", "Note": "keep me"})
    db.add_all([boss, worker])
    db.commit()
    headers = auth("super_admin")
    reply = client.get("/api/v1/uploads/templates/employee-specific", params={"fields": "FirstName,Bank,AccountNo,Designation,EmployeeReportsTo,JoiningDate"}, headers=headers)
    sheet = openpyxl.load_workbook(io.BytesIO(reply.content)).worksheets[0]
    header = [c.value for c in sheet[1]]
    assert header == ["EmployeeCode", "FirstName", "AccountNo", "Bank", "JoiningDate", "EmployeeReportsTo", "Designation"] and sheet.max_row == 1
    table = [header, ["W-1", "Waseem", "0213-999", "UBL", "05-Oct-2026", "B-1", "Senior Analyst"], ["NOPE", "Ghost", "", "", "", "", ""]]
    result = xlsx_import.import_specific(db, table)
    db.commit()
    assert result["employees updated"] == 1 and result["rows skipped"] == 1 and "NOPE" in result["problems"][0]
    db.expire_all()
    changed = db.scalar(select(Employee).where(Employee.code == "W-1"))
    assert (changed.name, changed.designation, changed.joining_date, changed.reports_to) == ("Waseem Khan", "Senior Analyst", "2026-10-05", "Big Boss (B-1)")
    assert (changed.profile["Bank"], changed.profile["AccountNo"]) == ("UBL", "0213-999")
    assert (changed.station, changed.cnic, changed.profile["MobileNo"], changed.profile["Note"]) == ("NTP INV", "42101-1111111-1", "0300-1111111", "keep me")  # not in the sheet: untouched
    assert xlsx_import.import_specific(db, [["EmployeeCode", "Bank"], ["W-1", ""]])["employees updated"] == 1
    db.expire_all()
    assert db.scalar(select(Employee).where(Employee.code == "W-1")).profile["Bank"] == "UBL"  # a blank cell changes nothing


def test_grid_templates_have_one_column_per_day(client, auth, people):
    headers = auth("hr_admin")
    reply = client.get("/api/v1/uploads/templates/attendance-register", params={"from_date": "2026-03-01", "to_date": "2026-03-03"}, headers=headers)
    sheet = openpyxl.load_workbook(io.BytesIO(reply.content)).worksheets[0]
    assert [c.value for c in sheet[1]] == ["EmployeeCode", "EmployeeName", "01-Mar-26", "02-Mar-26", "03-Mar-26"]
    assert client.get("/api/v1/uploads/templates/attendance-register", params={"from_date": "2026-01-01", "to_date": "2026-12-31"}, headers=headers).status_code == 422
    unscheduled = client.get("/api/v1/uploads/templates/unschedule-employee", headers=headers)
    assert [c.value for c in openpyxl.load_workbook(io.BytesIO(unscheduled.content)).worksheets[0][1]] == ["EmployeeCode", "EmployeeName", "ScheduleName"]


def test_parse_reads_dates_times_and_numbers_as_the_screens_expect(client, auth):
    headers = auth("employee")
    content = workbook([["EmployeeCode", "Date", "In", "Amount", "Note"], [1045, datetime(2026, 3, 2), time(9, 30, 5), 1500.0, None], [1046, date(2026, 3, 3), time(18, 0), 12.5, "‪Leave.pdf"]])
    table = parse(client, headers, "x.xlsx", content).json()
    assert table["rows"] == [["EmployeeCode", "Date", "In", "Amount", "Note"], ["1045", "2026-03-02", "09:30", "1500", ""], ["1046", "2026-03-03", "18:00", "12.5", "Leave.pdf"]]
    assert table["count"] == 2
    csv_table = parse(client, headers, "x.csv", "﻿A,B\n1,2\n\n".encode("utf-8")).json()
    assert csv_table["rows"] == [["A", "B"], ["1", "2"]]


def test_parse_refuses_bad_files(client, auth):
    headers = auth("employee")
    assert parse(client, headers, "x.xlsx", b"not a workbook").status_code == 422
    assert parse(client, headers, "x.pdf", b"%PDF").status_code == 422
    assert parse(client, headers, "x.csv", b"").status_code == 422
    assert parse(client, headers, "x.xlsx", workbook([[None]])).status_code == 422
    big = workbook([["A"], *[[i] for i in range(templates.MAX_ROWS + 5)]])
    assert parse(client, headers, "big.xlsx", big).status_code == 422
    assert client.post("/api/v1/uploads/parse", files={"file": ("x.csv", b"a")}).status_code == 401


def send(client, headers, kind, rows):
    return client.post(f"/api/v1/employees/import/{kind}", files={"file": ("x.xlsx", workbook(rows), "application/octet-stream")}, headers=headers)


def test_employee_sub_uploads(client, auth, db, people):
    from sqlalchemy import select

    from app.models import Employee, ListRecord

    hr = auth("hr_admin")
    staff = people["staff"]
    staff.cnic, staff.station = "42101-1111111-1", "KHI"
    people["other"].cnic, people["other"].account_status = "42101-2222222-2", "Inactive"
    people["other"].profile = {"LeavingDate": "2026-01-31", "LeavingReason": "Moved"}
    db.commit()

    # Specific: only the filled cells change
    out = send(client, hr, "specific", [["EmployeeCode", "FirstName", "Station", "Designation", "MobileNo"], ["E-1", "", "LHE", "Lead", "0300"], ["NOPE", "", "", "", ""]]).json()
    assert out["employees updated"] == 1 and out["rows skipped"] == 1 and "NOPE" in out["problems"][0]
    db.refresh(staff)
    assert (staff.station, staff.designation, staff.name, staff.profile["MobileNo"]) == ("LHE", "Lead", "Test Employee", "0300")

    # Rehire by CNIC: a still-active person is refused, a former employee comes back
    out = send(client, hr, "rehire", [["CnicNo", "Designation", "JoiningDate"], ["42101-1111111-1", "x", ""], ["42101-2222222-2", "Analyst", "2026-11-01"], ["0", "", ""]]).json()
    assert out["employees rehired"] == 1 and out["rows skipped"] == 2
    old = db.get(Employee, people["other"].id)
    db.refresh(old)
    assert old.account_status == "Inactive" and old.profile["_rehiredAs"]["code"]  # the old record stays as history
    back = db.scalar(select(Employee).where(Employee.code == old.profile["_rehiredAs"]["code"]))
    assert back.code != "E-2" and back.account_status == "Active" and back.designation == "Analyst" and back.joining_date == "2026-11-01"
    assert back.profile["PreviousCode"] == "E-2" and "LeavingDate" not in back.profile

    # Assets / education / history: appended once, shown as dd-Mon-yyyy
    assets = [["EmployeeCode", "Title", "AssetCategory", "AssetType", "RefNo", "SerialNo", "InPossession", "CheckInDate"], ["E-1", "Laptop", "IT", "Computer", "A1", "S1", "Yes", "2026-03-02"]]
    assert send(client, hr, "assets", assets).json()["assets added"] == 1
    again = send(client, hr, "assets", assets).json()
    assert again.get("assets added", 0) == 0 and again["rows skipped"] == 1
    db.refresh(staff)
    assert staff.profile["_assets"] == [{"title": "Laptop", "category": "IT", "type": "Computer", "refNo": "A1", "serialNo": "S1", "inPossession": "Yes", "checkIn": "02-Mar-2026", "checkOut": "", "description": ""}]
    assert send(client, hr, "education", [["EmployeeCode", "QualificationType", "InstituteName", "FieldOfStudy", "DateFrom"], ["E-1", "Masters", "SMIU", "CS", "2015-01-08"]]).json()["education rows added"] == 1
    assert send(client, hr, "history", [["EmployeeCode", "Organization", "Designation", "StartDate", "CurrentlyWorking"], ["E-1", "Amadeus", "Engineer", "2015-01-08", "yes"]]).json()["experience rows added"] == 1
    db.refresh(staff)
    assert staff.profile["_education"][0]["institute"] == "SMIU" and staff.profile["_work_history"][0]["currentlyWorking"] == "Yes"

    # Dependants go to the record store the Dependant Information screen reads
    out = send(client, hr, "dependants", [["EmployeeCode", "RefNo", "DependentName", "Relation", "CnicNo", "DateOFBirth", "MaritalStatus", "Nominee"], ["E-1", "d1", "Kashif", "Son", "123", "2010-05-14", "Single", "Yes"], ["E-1", "", "", "Son", "", "", "", ""]]).json()
    assert out["dependants added"] == 1 and out["rows skipped"] == 1
    saved = db.query(ListRecord).filter_by(screen=f"employee-dependants-{staff.id}").one()
    assert saved.cells[:7] == ["d1", "Kashif", "Son", "123", "2010-05-14", "Single", "No"] and saved.cells[7] == "Yes"


def test_employee_upload_rules(client, auth, people):
    hr = auth("hr_admin")
    assert send(client, hr, "assets", [["Title"], ["x"]]).status_code == 422  # no EmployeeCode column
    assert send(client, hr, "rehire", [["EmployeeCode"], ["E-1"]]).status_code == 422  # rehire is matched by CNIC
    assert send(client, hr, "nonsense", [["EmployeeCode"], ["E-1"]]).status_code == 404
    assert send(client, auth("employee"), "assets", [["EmployeeCode"], ["E-1"]]).status_code == 403


def test_rehire_respects_eligibility_and_the_blacklist(client, auth, db, people):
    hr = auth("hr_admin")
    other, staff = people["other"], people["staff"]
    other.cnic, other.account_status, other.profile = "42101-2222222-2", "Inactive", {"_rehire": {"eligible": "No"}}
    staff.cnic, staff.account_status, staff.profile = "42101-3333333-3", "Inactive", {"_watch": "Blacklist"}
    db.commit()
    out = send(client, hr, "rehire", [["CnicNo"], ["42101-2222222-2"], ["42101-3333333-3"]]).json()
    assert out.get("employees rehired", 0) == 0 and out["rows skipped"] == 2 and all("not eligible" in line for line in out["problems"])

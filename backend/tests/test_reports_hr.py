"""HR reports: Department Header Count, Employee Academics / Asset / Card / History / Location / Matrix / Profile / Role Report, Employee Utilization."""

import json
from datetime import datetime

from app.models import AuditLog, Department, Employee, EmployeePermission, ListRecord, RoleTemplate


def get(client, headers, report_id, status=200, **params):
    response = client.get(f"/api/v1/reports/{report_id}", params=params, headers=headers)
    assert response.status_code == status, response.text
    return response.json()


def staff(db, code, name, **fields):
    employee = Employee(code=code, name=name, **fields)
    db.add(employee)
    db.commit()
    return employee


def record(db, screen, cells, status=""):
    db.add(ListRecord(screen=screen, cells=cells, status=status))
    db.commit()


# ---- Department Header Count ----


def test_department_headcount_counts_by_day_and_names_who_has_no_department(client, auth, db, people):
    sales = Department(name="Sales")
    db.add(sales)
    db.flush()
    a = people["staff"]
    a.department_id, a.joining_date = sales.id, "2026-01-01"
    people["other"].joining_date = "2026-03-10"  # no department
    staff(db, "E-3", "Joins Later", department_id=sales.id, joining_date="2026-03-02")
    staff(db, "E-4", "Has Left", department_id=sales.id, joining_date="2025-01-01", account_status="Inactive", profile={"LeavingDate": "2026-03-03"})
    hr = auth("hr_admin")
    body = get(client, hr, "departmentheadercount", from_date="2026-03-01", to_date="2026-03-04")
    assert body["columns"][:3] == ["S#", "Department Name", "01/Mar/2026 (Sunday)"]
    rows = {row[1]: row[2:] for row in body["rows"]}
    assert rows["Sales"] == ["2", "3", "2", "2"]  # E-1 and E-4 on the 1st, E-3 joins on the 2nd, E-4 left on the 3rd
    assert rows["--"] == ["0", "0", "0", "0"] and body["rows"][-1][1] == "--"
    assert "Other Employee (E-2)" in body["note"]  # the employee without a department is named
    later = get(client, hr, "departmentheadercount", from_date="2026-03-10", to_date="2026-03-10")
    assert {row[1]: row[2] for row in later["rows"]}["--"] == "1"


# ---- Academics and assets ----


def test_academics_and_assets_list_the_stored_entries(client, auth, db, people):
    hr = auth("hr_admin")
    empty = get(client, hr, "employeeacademics")
    assert empty["rows"] == [] and "No education entries" in empty["note"]
    people["staff"].profile = {
        "_education": [{"qualification": "Bachelors", "institute": "NED", "field": "CS", "grade": "3.4", "from": "2015", "to": "2019", "description": "BS"}],
        "_assets": [
            {"title": "Laptop", "category": "IT", "type": "Hardware", "refNo": "A1", "serialNo": "S1", "inPossession": "Yes", "checkIn": "01-Jan-2026", "checkOut": ""},
            {"title": "Phone", "category": "IT", "type": "Hardware", "refNo": "A2", "serialNo": "S2", "inPossession": "No", "checkIn": "01-Jan-2025", "checkOut": "01-Jan-2026"},
        ],
    }
    db.commit()
    assert get(client, hr, "employeeacademics", code="E-1")["rows"] == [["1", "E-1", "Test Employee", "NED", "Bachelors", "CS", "3.4", "2015", "2019", "BS"]]
    everything = get(client, hr, "EmployeeAssetReport", code="E-1")  # no date filters: every asset is listed
    assert [row[7] for row in everything["rows"]] == ["Laptop", "Phone"]
    held = get(client, hr, "EmployeeAssetReport", code="E-1", t_show_in_possession="ON")
    assert [row[7] for row in held["rows"]] == ["Laptop"]
    out = get(client, hr, "EmployeeAssetReport", code="E-1", t_show_out_of_possession="ON", t_show_grouping_employee_wise="ON", checkin_date_from="2030-01-01")
    assert [row[7] for row in out["rows"]] == ["Phone"] and out["headers"]["0"].startswith("Employee : (E-1)")
    assert get(client, hr, "EmployeeAssetReport", code="E-2")["rows"] == []


# ---- Employee Card ----


def test_employee_card_uses_the_template_fields_and_cards_per_page(client, auth, db, people):
    hr = auth("hr_admin")
    e = people["staff"]
    e.designation, e.cnic, e.joining_date = "Analyst", "42101-1111111-1", "2026-02-03"
    e.profile = {"FatherName": "Father", "BloodGroup": "O+"}
    db.commit()
    plain = get(client, hr, "employeeCard", code="E-1")
    assert "default fields" in plain["note"] and len(plain["documents"]) == 1
    record(db, "org-card-template", ["Staff", json.dumps({"fields": ["Name", "Emp Id", "Date Of Joining", "Sub-Department", "Company Name"]})], "Active")
    both = get(client, hr, "employeeCard", template_type="Staff", code="E-1")
    sections = both["documents"][0]["sections"]
    assert both["note"] == "" and [s["title"] for s in sections] == ["Test Employee (E-1) - Front Card", "Test Employee (E-1) - Back Card"]
    assert sections[0]["pairs"] == [["Name", "Test Employee"], ["Emp Id", "E-1"], ["Date Of Joining", "03-Feb-2026"], ["Blood Group", "O+"]]
    assert sections[1]["pairs"] == [["Company Name", "The Apex Solutions"], ["Sub Department", "--"]]
    front = get(client, hr, "employeeCard", template_type="Staff", t_show_front_card_only="ON", cards_per_page="2")
    assert len(front["documents"]) == 1 and len(front["documents"][0]["sections"]) == 2  # two employees on one page, front side only
    assert len(get(client, hr, "employeeCard", cards_per_page="1")["documents"]) == 2


# ---- Employee History ----


def test_employee_history_derives_onboard_salary_rehire_and_exit(client, auth, db, people):
    hr = auth("hr_admin")
    a = people["staff"]
    a.joining_date = "2026-05-10"
    people["other"].joining_date = "2020-01-01"
    old = staff(db, "E-9", "Former Person", joining_date="2021-01-01", account_status="Inactive", profile={"LeavingDate": "2026-06-30", "_rehiredAs": {"id": 0, "code": "E-10", "on": "2026-07-05"}})
    new = staff(db, "E-10", "Former Person", joining_date="2026-07-05", profile={"_rehireOf": {"id": old.id, "code": "E-9", "left": "2026-06-30"}})
    record(db, "req:salary-changes", [{"employeeId": str(a.id), "values": {"Date": "2026-06-01", "PreviousSalary": "100000.00", "NewSalary": "120000.00"}}], "Approved")
    record(db, "req:salary-changes", [{"employeeId": str(a.id), "values": {"Date": "2026-08-01", "PreviousSalary": "120000.00", "NewSalary": "130000.00"}}], "Pending")
    db.add(AuditLog(action="update", resource="employee", resource_id=str(a.id), created_at=datetime(2026, 9, 1, 10, 30), detail={"changes": [{"type": "Change in Station", "from": "A", "to": "B"}]}))
    db.add(AuditLog(action="create", resource="employee", resource_id=str(new.id), created_at=datetime(2026, 7, 5, 9, 0), detail={"changes": [{"type": "Employee OnBoard", "from": "--", "to": "2026-07-05"}]}))
    db.commit()
    window = {"from_date": "2026-05-01", "to_date": "2026-12-31", "inactive_employees": "Former Person"}
    body = get(client, hr, "employeehistory", **window)
    assert body["columns"] == ["S#", "Date", "Change Type", "From", "To"]
    # In-Active Employees names restrict the report to those people only (not every active plus them).
    assert [row[1:] for row in body["rows"]] == [
        ["30-June-2026", "Change in Status", "Active", "Inactive"],
        ["05-July-2026", "Change in Rehire", "E-9", "E-10"],
        ["05-July-2026", "Change in Rehire", "E-9", "E-10"],
        ["05-July-2026 09:00:00 AM", "Employee OnBoard", "--", "2026-07-05"],
    ]
    assert body["headers"]["0"].startswith("Employee : (E-9) Former Person") and body["headers"]["2"].startswith("Employee : (E-10)")
    assert "(E-1)" not in " ".join(body["headers"].values())
    salary_only = get(client, hr, "employeehistory", from_date="2026-05-01", to_date="2026-12-31", employee="Test Employee", extras="Change In Salary")
    assert [row[2] for row in salary_only["rows"]] == ["Change in Salary"]
    assert get(client, hr, "employeehistory", **window, extras="Del Allowance & Deduction")["rows"] == []
    june = get(client, hr, "employeehistory", from_date="2026-06-15", to_date="2026-07-01", inactive_employees="Former Person")
    assert [row[2] for row in june["rows"]] == ["Change in Status"]


# ---- Employee Location ----


def test_employee_location_blocks_with_geo_and_locations(client, auth, db, people):
    hr = auth("hr_admin")
    people["staff"].station, people["staff"].punch = "Head Office", "77"
    people["other"].station = "Nowhere"
    record(db, "org-employee-geo", ["E-1", "Yes", "Yes", "10.1.1.1", "MOB1"], "Active")
    record(db, "ipRestriction", ["HQ", "24.8607", "67.0011", "150 m", "Head Office"])
    record(db, "ipRestriction", ["Branch", "25.0", "68.0", "100 m", "Other Station"])
    body = get(client, hr, "employeelocation")
    assert body["columns"] == ["S#", "Area Name", "Latitude", "Longitude", "Mobile Id", "Distance"]
    blocks = {line.split(" | ")[0]: (i, line) for i, line in body["headers"].items()}
    first = blocks["Name : Test Employee"][1]
    assert "Punch Code : 77\nDesignation : --" in first and "IP Address : 10.1.1.1 | Mobile Id : MOB1 | Lat/Long(Mobile) : --" in first
    assert body["rows"][int(blocks["Name : Test Employee"][0])][1:] == ["HQ", "24.8607", "67.0011", "MOB1", "150 m"]
    assert body["rows"][int(blocks["Name : Other Employee"][0])][1:] == ["--", "--", "--", "--", "--"]  # no geo data and no location for the station


# ---- Employee Matrix ----


def test_employee_matrix_counts_real_exits_and_turnover(client, auth, db, people):
    hr = auth("hr_admin")
    staff(db, "A", "A", joining_date="2025-03-01")
    staff(db, "B", "B", joining_date="2025-06-01", account_status="Inactive", profile={"LeavingDate": "2026-02-10"})
    staff(db, "C", "C", joining_date="2026-01-05")
    staff(db, "D", "D", joining_date="2026-02-01", account_status="Inactive", updated_at=datetime(2026, 4, 1))  # no leaving date: the last modification counts
    yearly = get(client, hr, "employeematrices", from_year="2025", to_year="2026")
    assert yearly["columns"] == ["S#", "Year", "Previous Employee", "New Joinings", "Total Employees", "Employee Exits", "Turnover Rate"]
    assert yearly["rows"] == [["1", "2025", "0", "2", "2", "0", "0.00%"], ["2", "2026", "2", "2", "2", "2", "100.00%"]]
    assert "1 former employees have no leaving date" in yearly["note"] and "2 employees have no joining date" in yearly["note"]
    monthly = get(client, hr, "employeematrices", from_year="2026", to_year="2026", t_show_turnover_ratio_monthly="ON")
    rows = {row[1]: row[2:] for row in monthly["rows"]}
    assert len(monthly["rows"]) == 12
    assert rows["January 2026"] == ["2", "1", "3", "0", "0.00%"] and rows["February 2026"] == ["3", "1", "3", "1", "33.33%"] and rows["April 2026"] == ["3", "0", "2", "1", "40.00%"]


# ---- Employee Profile ----


def test_employee_profile_is_one_document_per_employee(client, auth, db, people):
    hr = auth("hr_admin")
    e = people["staff"]
    e.cnic, e.designation, e.joining_date = "42101-1111111-1", "Analyst", "2026-02-03"
    e.profile = {"FatherName": "Father", "MobileNo": "0300-1234567", "Bank": "UBL", "_education": [{"institute": "NED", "qualification": "BS"}], "_assets": [{"title": "Laptop", "serialNo": "S1"}]}
    db.commit()
    body = get(client, hr, "employeeprofile", cnic_no="1111111")
    assert body["columns"] == [] and len(body["documents"]) == 1
    document = body["documents"][0]
    titles = [s.get("title") for s in document["sections"]]
    assert titles[:7] == ["General Information", "Additional Information", "Government Registration", "Bank Information", "Emergency Contact", "Health Insurance", "Company Information"]
    assert titles[-5:] == ["Academic Qualification", "Experience", "Documents", "Assets", "Salary"]
    assert document["subtitle"] == "Test Employee (E-1)"
    general = dict(document["sections"][0]["pairs"])
    assert general["Employee Code"] == "E-1" and general["Father Name"] == "Father" and dict(document["sections"][3]["pairs"])["Bank"] == "UBL"
    education = next(s for s in document["sections"] if s.get("title") == "Academic Qualification")
    assert education["rows"][0][:3] == ["1", "NED", "BS"]
    assert next(s for s in document["sections"] if s.get("title") == "Documents")["rows"] == []
    assert len(get(client, hr, "employeeprofile", mobile_no="03001234567")["documents"]) == 1
    assert get(client, hr, "employeeprofile", designation="Nobody")["documents"] == []
    for number in range(301):
        db.add(Employee(code=f"BULK-{number}", name=f"Bulk {number}"))
    db.commit()
    assert "at most 300" in get(client, hr, "employeeprofile", status=422)["detail"]


# ---- Employee Role Report ----


def test_employee_role_report_shows_y_n_per_permission(client, auth, db, people):
    hr = auth("hr_admin")
    people["other"].role_name = "SystemAdmin"
    custom = staff(db, "E-3", "Custom Role", role_name="Custom")
    db.add(RoleTemplate(name="Custom", permissions=["read:leave"]))
    db.add(EmployeePermission(employee_id=people["staff"].id, granted=["approve:leave"], revoked=["write:leave"]))
    db.commit()
    body = get(client, hr, "employeerolereport", application_modules="Leave")
    assert body["columns"] == ["S#", "Employee Name", "Detail", "Role Template Name", "Web Attendance", "Mobile Attendance", "Leave - View", "Leave - Add / Edit", "Leave - Delete", "Leave - Approve / Manage"]
    by_code = {row[2].split(" / ")[0]: row for row in body["rows"]}
    assert by_code["E-2"][6:] == ["Y", "Y", "Y", "Y"]  # full access
    assert by_code["E-1"][6:] == ["Y", "N", "N", "Y"]  # an ordinary employee, with Add / Edit taken away and Approve given
    assert by_code[custom.code][6:] == ["Y", "N", "N", "N"] and by_code["E-3"][3] == "Custom"
    reports = get(client, hr, "employeerolereport", application_modules="Reports")
    assert reports["columns"][6:] == ["Reports - HR reports", "Reports - Payroll reports"]
    assert "Choose an Application Module" in get(client, hr, "employeerolereport", status=422, application_modules="Select One")["detail"]


# ---- Employee Utilization ----


def test_employee_utilization_keeps_its_calculation(client, auth, db, people):
    body = get(client, auth("hr_admin"), "employeeutilization")
    assert body["rows"] == [["1", "--", "1", "1", "2", "50.00%"]]  # E-1 has a login, E-2 has none
    assert "active login" in body["note"]

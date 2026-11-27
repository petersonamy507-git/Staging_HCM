"""Report generation: data from the application's own tables, permissions and the unsupported answer."""

from app.models import ListRecord
from tests.test_attendance import add_shift, schedule
from tests.test_payroll import approve, configure, salary


def get(client, headers, report_id, **params):
    return client.get(f"/api/v1/reports/{report_id}", params=params, headers=headers)


def test_reports_are_hr_only_and_payroll_reports_need_payroll(client, auth):
    assert get(client, auth("employee"), "attendancedetail").status_code == 403
    assert get(client, auth("developer"), "salarysheet").status_code == 403
    assert get(client, auth("hr_admin"), "salarysheet", month="March", year="2026").status_code == 200


def test_unsupported_report_says_why(client, auth):
    body = get(client, auth("hr_admin"), "breakLogs").json()
    assert body["supported"] is False and body["rows"] == [] and "not recorded" in body["note"]


def test_attendance_reports_use_stored_punches(client, auth, db, people):
    hr = auth("hr_admin")
    add_shift(db)
    schedule(client, hr, people, {"2": "Day", "3": "Day", "4": "Day"})
    client.put("/api/v1/attendance/days", json={"rows": [
        {"employee_id": people["staff"].id, "day": "2026-03-02", "time_in": "09:45", "time_out": "18:00"},
        {"employee_id": people["staff"].id, "day": "2026-03-03", "time_in": "09:00", "time_out": "17:00"},
    ]}, headers=hr)
    window = {"from_date": "2026-03-02", "to_date": "2026-03-04", "code": "E-1"}
    detail = get(client, hr, "attendancedetail", **window).json()
    assert detail["supported"] and [row[-1] for row in detail["rows"]] == ["Present (Late)", "Present (Early)", "Absent"]
    assert [row[1] for row in get(client, hr, "latecomers", **window).json()["rows"]] == ["E-1"]
    assert len(get(client, hr, "absentemployees", **window).json()["rows"]) == 1
    only = get(client, hr, "attendancedetail", **window, t_show_present_only="ON").json()
    assert len(only["rows"]) == 2
    summary = get(client, hr, "monthlyattendancesummary", month="March", year="2026", code="E-1").json()
    assert summary["rows"][0][9] == "2"  # present days
    whole = get(client, hr, "attendancesummary", **window).json()
    row = dict(zip(whole["columns"], whole["rows"][0]))
    assert len(whole["columns"]) == 42 and whole["columns"][1:3] == ["Code", "Status"]
    assert (row["Code"], row["Schedule Days"], row["TotalPresent"], row["Present On Working Days"], row["TotalAbsent"], row["Total Late"], row["TotalEarlyOut"]) == ("E-1", "3", "2", "2", "1", "1", "1")
    assert (row["TotalScheduledTime"], row["Total Worked Time"], row["TotalAbsentTime"]) == ("27:00:00", "16:15:00", "09:00:00")


def test_payroll_reports_and_org_filters(client, auth, db, people):
    hr = auth("super_admin")
    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="50000")
    approve(client, hr, "advance-salary", people["staff"].id, {"Title": "Adv", "Date": "2026-03-05", "Amount": "7000"})
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    sheet = get(client, hr, "salarysheet", month="March", year="2026").json()
    assert sheet["rows"][0][1] == "E-1" and sheet["rows"][0][9] == "43,000.00"  # Net Pay is the last of the sheet's 10 columns
    assert sheet["rows"][-1][1] == "Total" and sheet["rows"][-1][9] == "43,000.00"
    advance = get(client, hr, "advancesalaryreport").json()
    assert advance["rows"][0][7] == "Adv" and advance["rows"][-1][1] == "Total"
    nobody = get(client, hr, "salarysheet", month="March", year="2026", station="Nowhere").json()
    assert nobody["rows"] == []


def test_hr_and_leave_reports(client, auth, db, people):
    hr = auth("hr_admin")
    people["staff"].profile = {"_assets": [{"title": "Laptop", "category": "IT", "type": "Computer", "refNo": "A1", "serialNo": "S1", "inPossession": "Yes"}]}
    db.add(ListRecord(screen="catalog-leave-type", cells=["Annual Leave"], status="Active"))
    db.commit()
    assets = get(client, hr, "EmployeeAssetReport").json()
    assert "Laptop" in assets["rows"][0] and "A1" in assets["rows"][0]
    listing = get(client, hr, "employeelistreport").json()
    assert {row[1] for row in listing["rows"]} == {"E-1", "E-2"} and "Code" in listing["columns"]
    employee = auth("employee")
    leave = client.post("/api/v1/requests/leave-request", json={"data": {"employeeId": people["staff"].id, "values": {"LeaveType": "Annual Leave", "FromDate": "2026-03-16", "ToDate": "2026-03-16", "Duration": "Full Day"}}}, headers=employee)
    assert leave.status_code == 201
    assert get(client, hr, "leaveRequest").json()["rows"][0][7] == "Annual Leave"
    too_big = get(client, hr, "attendancedetail", from_date="2026-01-01", to_date="2026-12-31")
    assert too_big.status_code == 422


def edit(client, headers, employee, **changes):
    body = {"code": employee.code, "name": employee.name, "station": employee.station, "designation": employee.designation, **changes}
    response = client.put(f"/api/v1/employees/{employee.id}", json=body, headers=headers)
    assert response.status_code == 200, response.text


def test_employee_history_lists_recorded_changes_per_employee(client, auth, db, people):
    hr = auth("hr_admin")
    staff = people["staff"]
    edit(client, hr, staff, station="ALP CDS", designation="Lead")
    db.refresh(staff)
    edit(client, hr, staff, station="NTP VG", designation="Lead", profile={"MobileNo": "03001234567"})
    client.patch(f"/api/v1/employees/{staff.id}/flags", json={"watch": "Blacklist"}, headers=hr)
    body = get(client, hr, "employeehistory").json()
    assert body["columns"] == ["S#", "Date", "Change Type", "From", "To"]
    assert [row[2:] for row in body["rows"]] == [
        ["Change in Station", "--", "ALP CDS"], ["Change in Employee Designation", "--", "Lead"],
        ["Change in Station", "ALP CDS", "NTP VG"], ["Change in Employee MobileNo", "--", "03001234567"], ["Blacklisted Employee", "Whitelist", "Blacklist"],
    ]
    assert [row[0] for row in body["rows"]] == ["1", "2", "3", "4", "5"]
    assert list(body["headers"]) == ["0"] and "(E-1) Test Employee" in body["headers"]["0"]
    only_station = get(client, hr, "employeehistory", extras="Change In Station").json()
    assert [row[2] for row in only_station["rows"]] == ["Change in Station", "Change in Station"]
    assert get(client, hr, "employeehistory", employee="Other Employee").json()["rows"] == []
    assert get(client, hr, "employeehistory", from_date="2001-01-01", to_date="2001-01-31").json()["rows"] == []


def test_employee_statistics_counts_joinings_and_exits_per_station_and_year(client, auth, db, people):
    hr = auth("hr_admin")
    staff, other = people["staff"], people["other"]
    staff.station, staff.joining_date = "ALP JD", "2026-01-01"
    other.station, other.joining_date, other.account_status = "ALP JD", "2026-03-10", "Inactive"
    db.add(ListRecord(screen="req:employee-exit", status="Approved", cells=[{"employeeId": other.id, "values": {"LeavingDate": "2026-06-30"}}]))
    db.commit()
    body = get(client, hr, "employeeStatistics", from_year="2025", to_year="2026").json()
    assert body["columns"] == ["S#", "Duration", "Station", "FirstDay Count", "LastDay Count", "Avg Count", "Left Count"]
    assert body["rows"] == [["1", "2026", "ALP JD", "1", "1", "1.00", "1"], ["2", "2025", "ALP JD", "0", "0", "0.00", "0"]]
    monthly = get(client, hr, "employeeStatistics", from_year="2026", to_year="2026", t_show_statistics_monthly="ON").json()
    assert len(monthly["rows"]) == 12 and monthly["rows"][0][1] == "Dec-2026"


def test_huge_or_reversed_ranges_are_refused_not_built(client, auth, people):
    hr = auth("hr_admin")
    huge = get(client, hr, "shiftreport", from_date="0001-01-01", to_date="9999-12-31")
    assert huge.status_code == 422
    assert get(client, hr, "shiftreport", from_date="2026-03-10", to_date="2026-03-01").status_code == 422
    assert get(client, hr, "monthlyattendancesummary", month_from="December", year_from="2026", month_to="October", year_to="2026").status_code == 422
    assert get(client, hr, "salarysheet", month="Smarch", year="abc").status_code == 422


def test_employee_list_filters_and_extra_columns(client, auth, db, people):
    hr = auth("hr_admin")
    staff, other = people["staff"], people["other"]
    staff.joining_date, staff.birthday = "2026-09-10", "2000-01-01"
    other.joining_date = "2025-01-05"
    staff.profile = {"Gender": "Female", "LeavingReason": "Moved", "EobiRegistrationNo": "EOBI-9"}
    db.commit()
    sept = get(client, hr, "employeelistreport", joining_date_from="2026-09-01", joining_date_to="2026-09-30").json()
    assert [row[1] for row in sept["rows"]] == ["E-1"] and sept["rows"][0][8] == "10-Sep-2026"
    assert [row[1] for row in get(client, hr, "employeelistreport", gender="Female").json()["rows"]] == ["E-1"]
    wide = get(client, hr, "employeelistreport", extras="Employee Age|Leaving Reason|EOBI Reg No:|Gender").json()
    assert wide["columns"][-4:] == ["Employee Age", "Gender", "Leaving Reason", "EOBI Reg No:"] or set(wide["columns"][-4:]) == {"Employee Age", "Gender", "Leaving Reason", "EOBI Reg No:"}
    row = [r for r in wide["rows"] if r[1] == "E-1"][0]
    assert "Moved" in row and "EOBI-9" in row


def test_leave_balance_filters_by_month(client, auth, db, people):
    from app.models import LeaveBalance

    db.add(LeaveBalance(employee_id=people["staff"].id, employee_code="E-1", employee_name="Test Employee", period_year=2026, period_month=9, figures={"Annual Leave - Balance": "3", "Late": "1"}, source="leave-balance:2026-09"))
    db.commit()
    hr = auth("hr_admin")
    assert len(get(client, hr, "leaveBalance", year="2026", month="September").json()["rows"]) == 1
    assert get(client, hr, "leaveBalance", year="2026", month="January").json()["rows"] == []


def test_finance_sees_salary_data_and_payroll_reports_only(client, auth, db, people):
    finance, employee = auth("finance"), auth("employee")
    assert client.get("/api/v1/payroll/payslips", headers=finance).status_code == 200
    assert client.get("/api/v1/payroll/payslips", headers=employee).status_code == 403
    assert get(client, finance, "salarysheet", month="March", year="2026").status_code == 200
    assert get(client, finance, "attendancedetail").status_code == 403
    assert get(client, finance, "employeelistreport").status_code == 403
    assert client.get("/api/v1/dashboard/payroll/monthly", params={"year": 2026}, headers=finance).status_code == 200
    assert client.get("/api/v1/dashboard/matrix", headers=finance).status_code == 403
    assert client.put(f"/api/v1/payroll/salaries/{people['staff'].id}", json={"payroll_setup": "x", "monthly_gross": "1", "details": {}}, headers=finance).status_code == 403  # no edit rights
    assert client.get("/api/v1/auth/me", headers=finance).json()["permissions"].count("approve:payroll") == 1


def test_finance_reads_payroll_lists_but_not_other_records(client, auth, db, people):
    db.add(ListRecord(screen="payroll-fund", cells=["Test Employee (E-1)", "Provident Fund"], status="Active"))
    db.add(ListRecord(screen="gazettedHolidays", cells=["Day", "2026-03-23", "ALL", "Active"], status="Active"))
    db.commit()
    finance = auth("finance")
    assert client.get("/api/v1/records/payroll-fund", headers=finance).status_code == 200
    assert client.get("/api/v1/records/gazettedHolidays", headers=finance).status_code == 403
    assert client.get("/api/v1/records/payroll-fund", headers=auth("employee")).status_code == 403


def test_the_shift_plan_detail_report_lists_each_shift_in_the_flowhcm_order(client, auth, db):
    add_shift(db, "Part Time 8pm to 1am", "08:00 PM", "01:00 AM")  # a shift made by the helper: the first cells only
    cells = ["Night Plan", "N9", "22:00", "06:00", "20:00", "23:30", "No", "Yes", "Yes", "02:00", "02:30", "", "", "05:00", "07:00", "Yes", "22:15", "23:00", "No", "No"]
    db.add(ListRecord(screen="catalog-shift", cells=cells, status="", created_by="Hafeez"))
    db.commit()
    hr = auth("hr_admin")
    report = get(client, hr, "shiftPlanReport").json()
    assert report["title"] == "Shift Plan Detail Report" and len(report["columns"]) == 32 and report["columns"][1:4] == ["Shift Code", "Shift Name", "Start Time"]
    assert len(report["rows"]) == 2
    row = dict(zip(report["columns"], next(r for r in report["rows"] if r[2] == "Night Plan")))
    assert (row["Shift Code"], row["Start Time"], row["End Time"], row["Break Time"]) == ("N9", "10:00:00 PM", "06:00:00 AM", "02:00:00 AM-02:30:00 AM")
    assert (row["Sign In Start Time Limit"], row["Sign In End Time Limit"], row["Sign Out Start Time Limit"], row["Sign Out End Time Limit"]) == ("08:00:00 PM", "11:30:00 PM", "05:00:00 AM", "07:00:00 AM")
    assert (row["Shift Rule Based"], row["Flag Late From Time"], row["Flag Late To Time"], row["Created By"], row["Status"], row["Modified By"]) == ("Yes", "10:15:00 PM", "11:00:00 PM", "Hafeez", "Active", "--")
    assert row["Flag Early From Time"] == "--" and row["Hour For Short Days"] == "--"  # not set: a dash
    assert len(get(client, hr, "shiftPlanReport", shift_name="night").json()["rows"]) == 1
    assert len(get(client, hr, "shiftPlanReport", shift_code="zzz").json()["rows"]) == 0

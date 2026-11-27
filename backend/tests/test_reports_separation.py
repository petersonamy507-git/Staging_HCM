"""Separation and leave reports: Employee Exit, Exit Interview, Clearance, Final Settlement, Leave Request, Leave Trend."""

from app.models import LeaveBalance, ListRecord
from app.services import reports as engine
from tests.test_payroll import configure, salary
from tests.test_separation import approvers, file_exit, template


def get(client, headers, report_id, **params):
    response = client.get(f"/api/v1/reports/{report_id}", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def add_leave(db, employee, first, last, kind="Casual Leave", days="1", status="Approved"):
    values = {"LeaveType": kind, "FromDate": first, "ToDate": last, "Days": days, "Duration": "Full Day", "Reason": "Imported"}
    db.add(ListRecord(screen="req:leave-request", status=status, cells=[{"employeeId": str(employee.id), "employee": employee.name, "code": employee.code, "values": values, "addedOn": "22-Oct-2026 04:51 AM"}]))
    db.commit()


def test_leave_request_lists_overlapping_leave_and_ignores_the_employment_status_clash(client, auth, db, people):
    hr = auth("hr_admin")
    add_leave(db, people["staff"], "2026-03-14", "2026-03-16", days="3")
    add_leave(db, people["other"], "2026-07-01", "2026-07-01")
    assert len(get(client, hr, "leaveRequest")["rows"]) == 2
    inside = get(client, hr, "leaveRequest", from_date="2026-03-15", to_date="2026-03-20")
    assert [(row[1], row[9], row[10]) for row in inside["rows"]] == [("E-1", "14-Mar-2026", "16-Mar-2026")]  # a leave that started before the range counts
    # "status" is also the Employee Status filter: a request status sent under that name must not empty the list
    assert len(get(client, hr, "leaveRequest", status="Approved")["rows"]) == 2
    assert get(client, hr, "leaveRequest", status="Rejected")["rows"] == []
    pending = get(client, hr, "leaveRequest", request_status="Pending", from_date="2026-03-01", to_date="2026-03-31")
    assert pending["rows"] == []
    outside = get(client, hr, "leaveRequest", from_date="2026-10-26", to_date="2026-10-26")
    assert outside["rows"] == [] and "No leave request falls between 26-Oct-2026 and 26-Oct-2026" in outside["note"] and "14-Mar-2026" in outside["note"]
    assert [row[1] for row in get(client, hr, "leaveRequest", leave_type="Casual Leave", employee="Other Employee")["rows"]] == ["E-2"]


def test_leave_trend_company_department_and_individual(client, auth, db, people):
    hr = auth("hr_admin")
    for name in ("Annual Leave", "Casual Leave", "Sick Leave"):
        db.add(ListRecord(screen="catalog-leave-type", cells=[name, "10", []], status="Active"))
    add_leave(db, people["staff"], "2026-03-30", "2026-04-02", days="4")  # two days in March, two in April
    add_leave(db, people["other"], "2026-04-01", "2026-04-01", kind="Sick Leave")
    db.add(LeaveBalance(employee_code="E-2", employee_id=people["other"].id, employee_name="Other Employee", period_year=2026, period_month=4, figures={"Sick Leave - Availed Leave": 2.0}))
    db.add(ListRecord(screen="req:leave-request", status="Pending", cells=[{"employeeId": str(people["staff"].id), "values": {"LeaveType": "Annual Leave", "FromDate": "2026-04-10", "ToDate": "2026-04-10", "Days": "1"}}]))
    db.commit()
    window = {"month": "March", "year": "2026", "to_month": "April", "to_year": "2026"}

    company = get(client, hr, "leaveTrend", leave_trend_type="Company wise", **window)
    assert company["title"] == "Leave Trend Report" and company["subtitle"] == "From March 2026 to April 2026"
    assert company["columns"] == ["S#", "Month", "Sick Leave", "Casual Leave", "Annual Leave"]
    assert company["rows"] == [["1", "March 2026", "0.00", "2.00", "0.00"], ["2", "April 2026", "2.00", "2.00", "0.00"]]  # the balance import (2) beats the request (1); the pending leave is not counted
    assert company["chart"]["type"] == "line" and company["chart"]["labels"] == ["March 2026", "April 2026"]
    assert {s["name"]: s["values"] for s in company["chart"]["series"]} == {"Sick Leave": [0.0, 2.0], "Casual Leave": [2.0, 2.0], "Annual Leave": [0.0, 0.0]}

    personal = get(client, hr, "leaveTrend", leave_trend_type="Individual Leave Trend", employee="Test Employee", **window)
    assert personal["rows"] == [["1", "March 2026", "0.00", "2.00", "0.00"], ["2", "April 2026", "0.00", "2.00", "0.00"]]
    assert personal["headers"]["0"].startswith("Code : E-1 | Name : Test Employee | Station : ")
    assert personal["chart"]["title"] == "Leave trend of Test Employee"

    everyone = get(client, hr, "leaveTrend", leave_trend_type="Individual Leave Trend", **window)
    assert sorted(everyone["headers"]) == ["0", "2"] and "choose one Employee" in everyone["note"]

    by_department = get(client, hr, "leaveTrend", leave_trend_type="Department wise", **window)
    assert by_department["headers"]["0"] == "Department : --" and by_department["chart"]["series"] == [{"name": "--", "values": [2.0, 4.0]}]

    one_month = get(client, hr, "leaveTrend", leave_trend_type="Company wise", month="March", year="2026")
    assert one_month["subtitle"] == "From March 2026 to March 2026" and one_month["chart"]["type"] == "bar" and len(one_month["rows"]) == 1
    assert get(client, hr, "leaveTrend", leave_trend_type="Company wise", month="March", year="2026", leave_type="Sick Leave")["columns"] == ["S#", "Month", "Sick Leave"]
    assert client.get("/api/v1/reports/leaveTrend", params={"month": "April", "year": "2026", "to_month": "March", "to_year": "2026"}, headers=hr).status_code == 422


def test_employee_exit_uses_requests_then_the_employee_record(client, auth, db, people):
    hr = auth("hr_admin")
    left = people["other"]
    left.account_status, left.profile = "Inactive", {"LeavingDate": "2026-03-10", "LeavingReason": "Better opportunity", "ResignDate": "2026-03-01"}
    gone = engine.Employee(code="E-3", name="No Date Employee", account_status="Inactive")
    db.add(gone)
    db.commit()
    window = {"from_month": "March", "from_year": "2026", "to_month": "March", "to_year": "2026"}

    derived = get(client, hr, "employeeClearance", **window)
    assert [(r[1], r[8], r[9], r[10], r[-1]) for r in derived["rows"]] == [("E-2", "Better opportunity", "01-Mar-2026", "10-Mar-2026", "Employee record (Inactive)")]
    assert "come from the employee record" in derived["note"] and "1 inactive employees have no leaving date" in derived["note"]
    assert len(get(client, hr, "employeeClearance")["rows"]) == 2  # no range: the employee without a date is listed too
    assert get(client, hr, "employeeClearance", **{**window, "from_month": "May", "to_month": "May"})["rows"] == []

    file_exit(client, auth("hr_admin"), people["staff"].id, LeavingDate="2026-03-16", ResignationDate="2026-02-10")
    both = get(client, hr, "employeeClearance", **window)
    assert [(r[1], r[7], r[-1]) for r in both["rows"]] == [("E-2", "--", "Employee record (Inactive)"), ("E-1", "Resignation", "Exit request (Approved)")]
    only_requests = get(client, hr, "employeeClearance", status="Approved", **window)  # a request status sent as `status` must not hide the exits
    assert [r[1] for r in only_requests["rows"]] == ["E-1"] and only_requests["rows"][0][9] == "10-Feb-2026"
    assert get(client, hr, "employeeClearance", request_status="Rejected", **window)["rows"] == []
    assert get(client, auth("hr_admin"), "employeeClearance", t_show_employees_clearance_check_list="ON", **window)["columns"][-1] == "Clearance Check List"


def test_exit_interview_and_clearance_follow_the_exit_flow(client, auth, db, people):
    hr = auth("hr_admin")
    empty = get(client, hr, "ExitInterviewReport")
    assert empty["rows"] == [] and "needs an export from FlowHCM" in empty["note"]
    assert "needs an export from FlowHCM" in get(client, hr, "clearanceReport")["note"]

    first, second = approvers(db, "Clearer One", "Clearer Two")
    template(db, "Standard", [f"{first.name} ({first.code})", f"{second.name} ({second.code})"])
    file_exit(client, auth("hr_admin"), people["staff"].id, LeavingDate="2026-03-16", IsClearance="Yes", ClearanceTemplate="Standard", ExitInterview="Yes")
    window = {"from_month": "March", "from_year": "2026", "to_month": "March", "to_year": "2026"}

    clearance = get(client, hr, "clearanceReport", **window)
    assert clearance["rows"][0][1:] == ["E-1", "Test Employee", "", "Resignation", "16-Mar-2026", "Standard", "Clearer One (Pending) > Clearer Two (Pending)", "Pending"]
    assert get(client, hr, "clearanceReport", status="Approved", **window)["rows"] == []
    checklist = get(client, hr, "employeeClearance", t_show_employees_clearance_check_list="ON", **window)
    assert checklist["rows"][0][-1] == "Clearer One (Pending) > Clearer Two (Pending)"

    interview = client.get("/api/v1/requests/exit-interview", headers=hr).json()["items"][0]
    client.put(f"/api/v1/separation/interviews/{interview['id']}", json={"template": "Standard", "answers": [], "evaluation": "Good", "remarks": "Better offer", "interview_date": "2026-03-15"}, headers=hr)
    done = get(client, hr, "ExitInterviewReport", **window)
    assert done["rows"][0][1:] == ["E-1", "Test Employee", "", "Resignation", "16-Mar-2026", "Standard", "15-Mar-2026", "Good", "Hr Admin", "Better offer", "Completed"]
    assert get(client, hr, "ExitInterviewReport", evaluation_status="Good", **window)["rows"] != []
    assert get(client, hr, "ExitInterviewReport", evaluation_status="Poor", **window)["rows"] == []
    assert get(client, hr, "ExitInterviewReport", from_month="May", from_year="2026", to_month="May", to_year="2026")["rows"] == []


def test_final_settlement_still_lists_the_employee_after_the_exit(client, auth, db, people):
    hr = auth("super_admin")
    assert client.get("/api/v1/reports/finalSettlement", headers=auth("developer")).status_code == 403
    empty = get(client, hr, "finalSettlement", month="March", year="2026")
    assert empty["rows"] == [] and "needs an export from FlowHCM" in empty["note"]

    configure(db, basicPercent="100", taxSlabs="[]", deductions="[]")
    salary(client, hr, people["staff"].id, gross="30000")
    file_exit(client, auth("hr_admin"), people["staff"].id, LeavingDate="2026-03-16")
    exit_id = client.post("/api/v1/separation/final-settlement/preview", headers=hr).json()[0]["exit_id"]
    client.post("/api/v1/separation/final-settlement/save", json={"exit_ids": [exit_id]}, headers=hr)
    slip = client.get("/api/v1/payroll/payslips", params={"payslip_type": "FnF"}, headers=hr).json()["items"][0]
    client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=hr)
    client.post("/api/v1/payroll/payslips/disburse", json={"ids": [slip["id"]]}, headers=hr)
    assert client.get("/api/v1/employees/" + str(people["staff"].id), headers=hr).json()["account_status"] == "Inactive"

    extras = "Gross Salary|Leaving Date|FnF start date|FnF End Date|FnF Days|Employee Exit Type|Total Period of Service"
    body = get(client, hr, "finalSettlement", month="March", year="2026", extras=extras)
    assert body["columns"] == ["S#", "Employee Code", "Employee Name", "Designation", "Department", "Gross Salary", "Leaving Date", "FnF start date", "FnF End Date", "FnF Days", "Total Period of Service",
                               "Employee Exit Type", "Additions", "Deductions", "Income Tax", "FnF Total", "Status"] or body["columns"][5:12] == ["Gross Salary", "Leaving Date", "FnF start date", "FnF End Date", "FnF Days", "Employee Exit Type", "Total Period of Service"]
    row = dict(zip(body["columns"], body["rows"][0]))
    assert (row["Employee Code"], row["Gross Salary"], row["Leaving Date"], row["FnF start date"], row["FnF End Date"], row["FnF Days"], row["Employee Exit Type"], row["FnF Total"]) == (
        "E-1", "16,000.00", "16-Mar-2026", "01-Mar-2026", "16-Mar-2026", "16", "Resignation", "16,000.00")
    assert body["rows"][-1][1] == "Total" and body["rows"][-1][-2] == "16,000.00"
    assert get(client, hr, "finalSettlement", month="April", year="2026")["rows"] == []
    assert "No final settlement (FnF) payslip matches" in get(client, hr, "finalSettlement", month="April", year="2026")["note"]
    # the exit itself is still reported although the employee is now inactive
    assert [r[1] for r in get(client, hr, "employeeClearance", from_month="March", from_year="2026", to_month="March", to_year="2026")["rows"]] == ["E-1"]

"""Multi-level approval routing, the leave balance check and the /records guard."""

import json
from datetime import date

from app.core.security import hash_password
from app.models import Employee, LeaveQuota, User
from tests.conftest import PASSWORD

CHAINS = "/api/v1/settings/approval-chains"


def save_chain(client, headers, screen, chain):
    response = client.put(CHAINS, json={"values": {screen: json.dumps(chain)}}, headers=headers)
    assert response.status_code == 200, response.text


def login(client, email):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def manager_setup(db, people):
    """Test Employee reports to Line Manager, who has an employee login; Approver Two is a named second level."""
    manager = Employee(code="M-1", name="Line Manager")
    second = Employee(code="A-2", name="Approver Two")
    db.add_all([manager, second])
    db.flush()
    people["staff"].reports_to = "Line Manager"
    for employee, email in ((manager, "manager@example.com"), (second, "second@example.com")):
        db.add(User(email=email, full_name=employee.name, password_hash=hash_password(PASSWORD), role="employee", employee_id=employee.id))
    db.commit()
    return manager, second


def test_two_level_chain_routes_to_manager_then_named_employee(client, auth, db, people):
    manager, second = manager_setup(db, people)
    save_chain(client, auth("hr_admin"), "attendance-request", {
        "mode": "multi", "levels": [{"type": "manager"}, {"type": "employee", "employee": "Approver Two (A-2)"}],
    })
    url = "/api/v1/requests/attendance-request"
    created = client.post(url, json={"data": {"employeeId": people["staff"].id, "values": {"Reason": "Forgot"}}}, headers=auth("employee"))
    assert created.status_code == 201, created.text
    row = created.json()
    assert [step["name"] for step in row["data"]["route"]] == ["Line Manager", "Approver Two"]
    request_id = row["id"]

    # The second approver sees it but cannot act before the manager.
    as_second = login(client, "second@example.com")
    listed = client.get(url, headers=as_second).json()
    assert listed["total"] == 1 and listed["items"][0]["can_decide"] is False
    early = client.patch(f"{url}/{request_id}/decision", json={"decision": "Approved"}, headers=as_second)
    assert early.status_code == 403

    as_manager = login(client, "manager@example.com")
    first = client.patch(f"{url}/{request_id}/decision", json={"decision": "Approved"}, headers=as_manager)
    assert first.status_code == 200 and first.json()["status"] == "Pending" and first.json()["data"]["level"] == 1

    mine = client.get(url, headers=as_second).json()["items"][0]
    assert mine["awaiting_me"] is True and mine["final_on_approve"] is True
    last = client.patch(f"{url}/{request_id}/decision", json={"decision": "Approved"}, headers=as_second)
    assert last.status_code == 200 and last.json()["status"] == "Approved"
    assert [step["by"] for step in last.json()["data"]["approvals"]] == ["Line Manager", "Approver Two"]


def test_hr_out_of_turn_approval_is_forced(client, auth, db, people):
    manager_setup(db, people)
    save_chain(client, auth("hr_admin"), "shift-request", {"mode": "multi", "levels": [{"type": "manager"}]})
    url = "/api/v1/requests/shift-request"
    request_id = client.post(url, json={"data": {"employeeId": people["staff"].id}}, headers=auth("employee")).json()["id"]
    forced = client.patch(f"{url}/{request_id}/decision", json={"decision": "Approved"}, headers=auth("hr_admin"))
    assert forced.status_code == 200 and forced.json()["status"] == "Forcefully Approved"


def test_auto_approved_chain_and_unrelated_employee_blocked(client, auth, db, people):
    save_chain(client, auth("hr_admin"), "worksheet", {"mode": "auto", "levels": []})
    url = "/api/v1/requests/worksheet"
    row = client.post(url, json={"data": {"employeeId": people["staff"].id}}, headers=auth("employee")).json()
    assert row["status"] == "Approved" and row["data"]["approvals"][0]["by"] == "Auto Approved"
    other = client.post(url, json={"data": {"employeeId": people["other"].id}}, headers=auth("employee"))
    assert other.status_code == 403


def test_flag_toggles_mark(client, auth, people):
    url = "/api/v1/requests/attendance-request"
    request_id = client.post(url, json={"data": {"employeeId": people["staff"].id}}, headers=auth("employee")).json()["id"]
    marked = client.patch(f"{url}/{request_id}/flag", json={"flag": True}, headers=auth("employee"))
    assert marked.status_code == 200 and marked.json()["data"]["flag"] == "Mark"


def add_quota(db, employee, allowed="2"):
    db.add(LeaveQuota(
        employee_code=employee.code, employee_id=employee.id, employee_name=employee.name, leave_type="Annual Leave",
        quota_start=date(2026, 1, 1), quota_end=date(2026, 12, 31), allowed=allowed, source="leave-quota:2026",
    ))
    db.commit()


def test_leave_days_skip_weekends_and_holidays(client, auth):
    hr = auth("hr_admin")
    # Fri 2026-03-20 .. Tue 2026-03-24; Mon 23-Mar is a holiday -> Fri + Tue = 2 days.
    assert client.post("/api/v1/records/gazettedHolidays", json={"cells": ["Pakistan Day", "23-Mar-2026", "--ALL--", "Active"], "status": "Active"}, headers=hr).status_code == 201
    days = client.get("/api/v1/leave/days", params={"from_date": "2026-03-20", "to_date": "2026-03-24"}, headers=hr).json()
    assert float(days["days"]) == 2
    half = client.get("/api/v1/leave/days", params={"from_date": "2026-03-20", "to_date": "2026-03-20", "duration": "Half Day"}, headers=hr).json()
    assert float(half["days"]) == 0.5


def test_leave_request_checks_balance_and_counts_pending(client, auth, db, people):
    add_quota(db, people["staff"], allowed="2")
    url = "/api/v1/requests/leave-request"
    values = {"LeaveType": "Annual Leave", "FromDate": "2026-03-16", "ToDate": "2026-03-17", "Duration": "Full Day", "Days": "99"}
    ok = client.post(url, json={"data": {"employeeId": people["staff"].id, "values": values}}, headers=auth("employee"))
    assert ok.status_code == 201, ok.text
    assert ok.json()["data"]["values"]["Days"] == "2"  # recomputed by the server

    summary = client.get("/api/v1/leave/summary", params={"employee_id": people["staff"].id, "on": "2026-03-16"}, headers=auth("employee")).json()
    assert float(summary[0]["pending"]) == 2 and float(summary[0]["available"]) == 0

    more = client.post(url, json={"data": {"employeeId": people["staff"].id, "values": {**values, "FromDate": "2026-03-18", "ToDate": "2026-03-18"}}}, headers=auth("employee"))
    assert more.status_code == 422 and "Insufficient" in more.json()["detail"]
    other = client.get("/api/v1/leave/summary", params={"employee_id": people["other"].id}, headers=auth("employee"))
    assert other.status_code == 403


def test_records_hide_request_rows_and_share_catalogs(client, auth, people):
    client.post("/api/v1/requests/leave-request", json={"data": {}}, headers=auth("employee"))
    assert client.get("/api/v1/records/req:employee-transfer", headers=auth("developer")).status_code == 404
    assert client.put("/api/v1/records/req:employee-transfer/1", json={"cells": []}, headers=auth("hr_admin")).status_code == 404
    hr = auth("hr_admin")
    assert client.post("/api/v1/records/catalog-shift", json={"cells": ["S1", "Morning"], "status": "Active"}, headers=hr).status_code == 201
    shared = client.get("/api/v1/records/catalog-shift", headers=auth("employee"))
    assert shared.status_code == 200 and shared.json()["total"] == 1
    assert client.get("/api/v1/records/employee-dependants-1", headers=auth("employee")).status_code == 403


def test_layer_two_and_department_head_resolve(client, auth, db, people):
    from app.models import Department

    manager, second = manager_setup(db, people)
    manager.reports_to = "Approver Two (A-2)"
    department = Department(name="Ops", head="Approver Two (A-2)")
    db.add(department)
    db.flush()
    people["staff"].department_id = department.id
    db.commit()
    save_chain(client, auth("hr_admin"), "exemption-request", {"mode": "multi", "levels": [
        {"type": "other", "role": "Employee Line Manager's Line Manager [Layer 2]"},
        {"type": "other", "role": "Employee Department Head"},
        {"type": "other", "role": "Employee Station Head"},
    ]})
    row = client.post("/api/v1/requests/exemption-request", json={"data": {"employeeId": people["staff"].id}}, headers=auth("employee")).json()
    assert [step["name"] for step in row["data"]["route"]] == ["Approver Two", "Approver Two", "HR (no approver found)"]


def leave_type(db, name, **at):
    from app.models import ListRecord

    cells = [name, "10", [], [], [], "--ALL--", "Yes"] + ["No"] * 8 + ["Full leaves quota will be assigned from the month of joining", "0", "From Joining Date", "0", "0", "Yes", "Yes", "No", "0"]
    for index, value in at.items():
        cells[int(index[1:])] = value
    db.add(ListRecord(screen="catalog-leave-type", cells=cells, status=""))
    db.commit()


def test_company_leave_rules(client, auth, db, people):
    employee = auth("employee")
    staff = people["staff"]
    ask = lambda kind, **values: client.post("/api/v1/requests/leave-request", json={"data": {"employeeId": staff.id, "values": {"LeaveType": kind, "FromDate": "2026-03-16", "ToDate": "2026-03-16", "Duration": "Full Day", **values}}}, headers=employee)
    leave_type(db, "Annual Leave")
    leave_type(db, "Sick Leave", c21="1")
    leave_type(db, "Maternity Leave", c5="Female", c21="1")

    # on probation only sick leave is allowed, and a medical leave needs its document
    staff.employment_status = "Probation"
    db.commit()
    blocked = ask("Annual Leave")
    assert blocked.status_code == 422 and "only sick leave" in blocked.json()["detail"]
    needs_document = ask("Sick Leave")
    assert needs_document.status_code == 422 and "supporting document" in needs_document.json()["detail"]
    assert ask("Sick Leave", Attachment="certificate.pdf").status_code == 201

    # confirmed staff can take annual leave, and gendered leave is checked against the profile
    staff.employment_status, staff.profile = "Permanent", {"Gender": "Male"}
    db.commit()
    assert ask("Annual Leave", FromDate="2026-03-17", ToDate="2026-03-17").status_code == 201
    wrong = ask("Maternity Leave", FromDate="2026-03-18", ToDate="2026-03-18", Attachment="x.pdf")
    assert wrong.status_code == 422 and "only for female" in wrong.json()["detail"]
    staff.employment_status = "Notice Period"
    db.commit()
    assert "Notice Period" in ask("Annual Leave", FromDate="2026-03-19", ToDate="2026-03-19").json()["detail"]


def test_leave_defaults_to_line_manager_then_hr(client, auth, db, people):
    from app.models import Employee

    manager = Employee(code="M-9", name="Line Manager", reports_to="")
    db.add(manager)
    db.flush()
    people["staff"].reports_to = "Line Manager (M-9)"
    from app.models import User
    from app.core.security import hash_password

    db.add(User(email="mgr@example.com", full_name="Line Manager", role="employee", employee_id=manager.id, password_hash=hash_password("Sup3rSecret!!")))
    db.commit()
    leave_type(db, "Annual Leave")
    created = client.post("/api/v1/requests/leave-request", json={"data": {"employeeId": people["staff"].id, "values": {"LeaveType": "Annual Leave", "FromDate": "2026-03-16", "ToDate": "2026-03-16", "Duration": "Full Day"}}}, headers=auth("employee")).json()
    assert [step["name"] for step in created["data"]["route"]] == ["Line Manager", "HR"]
    path = f"/api/v1/requests/leave-request/{created['id']}/decision"
    mgr = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"email": "mgr@example.com", "password": "Sup3rSecret!!"}).json()["access_token"]}
    first = client.patch(path, json={"decision": "Approved"}, headers=mgr).json()
    assert first["status"] == "Pending"  # the manager approved; HR is next
    done = client.patch(path, json={"decision": "Approved"}, headers=auth("hr_admin")).json()
    assert done["status"] == "Approved"  # HR's own step, not an override

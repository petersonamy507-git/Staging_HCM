"""Letters (templates, issue, requests, the confirmation draft) and the Help Desk."""

from app.models import EmployeeSalary, Letter, ListRecord


def post(client, headers, path, body=None, **kw):
    return client.post(f"/api/v1{path}", json=body, headers=headers, **kw)


def prepare(db, people):
    staff = people["staff"]
    staff.cnic, staff.designation, staff.joining_date, staff.station, staff.employee_group = "42101-1111111-1", "Engineer", "2024-03-04", "KHI", "Zenium"
    staff.profile = {"FatherName": "Ahmed Khan"}
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="Apex", monthly_gross=85000))
    db.commit()


def test_default_templates_and_a_filled_letter(client, auth, db, people):
    prepare(db, people)
    hr = auth("hr_admin")
    kinds = client.get("/api/v1/letters/kinds", headers=auth("employee")).json()
    names = {item["kind"] for item in kinds}
    assert {"Offer Letter", "Bank Letter", "Confirmation Letter", "Show Cause Notice", "Salary Certificate"} <= names
    assert {item["kind"] for item in kinds if item["requestable"]} == {"Letter of Employment", "Bank Letter", "Salary Certificate", "Visa Letter"}

    preview = post(client, hr, "/letters/preview", {"employee_id": people["staff"].id, "kind": "Bank Letter", "fields": {"Bank Name": "UBL", "Addressed To": "The Manager", "Purpose": "a car loan"}}).json()
    assert "Test Employee" in preview["body"] and "PKR 85,000" in preview["body"] and "Zenium" in preview["body"] and "UBL" in preview["body"] and preview["missing"] == []
    partial = post(client, hr, "/letters/preview", {"employee_id": people["staff"].id, "kind": "Bank Letter", "fields": {}}).json()
    assert {"bank_name", "addressed_to", "purpose"} <= set(partial["missing"])
    assert post(client, auth("employee"), "/letters/preview", {"employee_id": people["staff"].id, "kind": "Bank Letter"}).status_code == 403


def test_draft_edit_issue_and_cancel_with_privacy(client, auth, db, people):
    prepare(db, people)
    hr, staff = auth("hr_admin"), auth("employee")
    made = post(client, hr, "/letters", {"employee_id": people["staff"].id, "kind": "Warning Letter", "fields": {"Warning Level": "First", "Incident Date": "2026-03-02", "Details": "Late 5 days", "Expected Improvement": "On time"}}).json()
    assert made["status"] == "Draft" and made["ref_no"].startswith("LTR-") and "02 March 2026" in made["body"]
    assert client.get("/api/v1/letters", headers=staff).json()["total"] == 0  # a draft is not the employee's yet
    assert client.get(f"/api/v1/letters/{made['id']}", headers=staff).status_code == 404

    edited = client.put(f"/api/v1/letters/{made['id']}", json={"subject": "First warning", "body": "Edited body"}, headers=hr).json()
    assert edited["body"] == "Edited body"
    issued = post(client, hr, f"/letters/{made['id']}/issue").json()
    assert issued["status"] == "Issued" and issued["issued_by"] == "Hr Admin"
    assert client.put(f"/api/v1/letters/{made['id']}", json={"subject": "x", "body": "y"}, headers=hr).status_code == 409
    mine = client.get("/api/v1/letters", headers=staff).json()
    assert mine["total"] == 1 and client.get(f"/api/v1/letters/{made['id']}", headers=staff).status_code == 200
    assert "ready" in client.get("/api/v1/notifications", headers=staff).json()["items"][0]["title"]
    assert client.get(f"/api/v1/letters/{made['id']}", headers=auth("developer")).status_code == 404
    assert post(client, hr, f"/letters/{made['id']}/cancel").json()["status"] == "Cancelled"
    assert client.get("/api/v1/letters", headers=staff).json()["total"] == 0


def test_an_employee_requests_a_letter_and_hr_approval_issues_it(client, auth, db, people):
    prepare(db, people)
    employee, hr = auth("employee"), auth("hr_admin")
    created = post(client, employee, "/requests/letter-request", {"data": {"employeeId": people["staff"].id, "values": {"LetterType": "Salary Certificate", "AddressedTo": "Standard Chartered", "Purpose": "an account"}}}).json()
    assert created["status"] == "Pending" and created["data"]["route"] == []  # HR alone decides
    assert db.query(Letter).count() == 0
    assert client.get("/api/v1/notifications", headers=hr).json()["items"][0]["title"].startswith("New Letter Request")
    done = client.patch(f"/api/v1/requests/letter-request/{created['id']}/decision", json={"decision": "Approved"}, headers=hr).json()
    assert done["status"] == "Approved"
    letters = client.get("/api/v1/letters", headers=employee).json()
    assert letters["total"] == 1 and letters["items"][0]["kind"] == "Salary Certificate" and "Standard Chartered" in letters["items"][0]["body"]


def test_confirmation_letter_is_drafted_when_probation_ends(client, auth, db, people):
    prepare(db, people)
    staff = people["staff"]
    staff.employment_status = "Probation"
    db.commit()
    hr = auth("hr_admin")
    body = {"code": staff.code, "name": staff.name, "station": staff.station, "designation": staff.designation, "employment_status": "Permanent"}
    assert client.put(f"/api/v1/employees/{staff.id}", json=body, headers=hr).status_code == 200
    drafts = client.get("/api/v1/letters", params={"kind": "Confirmation Letter"}, headers=hr).json()
    assert drafts["total"] == 1 and drafts["items"][0]["status"] == "Draft" and drafts["items"][0]["source"] == "auto"
    client.put(f"/api/v1/employees/{staff.id}", json={**body, "designation": "Lead"}, headers=hr)
    assert client.get("/api/v1/letters", params={"kind": "Confirmation Letter"}, headers=hr).json()["total"] == 1  # not drafted twice


def test_help_desk_flow(client, auth, db, people):
    staff, hr = auth("employee"), auth("hr_admin")
    opened = post(client, staff, "/helpdesk/tickets", {"category": "Payroll / Salary", "subject": "Wrong deduction", "description": "March salary has an unexpected deduction.", "priority": "High"}).json()
    assert opened["status"] == "Open" and opened["ref_no"].startswith("HD-") and opened["mine"]
    assert "Wrong deduction" in client.get("/api/v1/notifications", headers=hr).json()["items"][0]["title"]
    assert client.get("/api/v1/helpdesk/tickets", headers=auth("developer")).json()["total"] == 0

    note = post(client, hr, f"/helpdesk/tickets/{opened['id']}/comments", {"body": "Checking payroll first.", "internal": True}).json()
    assert note["status"] == "In Progress" and len(note["comments"]) == 1
    assert client.get(f"/api/v1/helpdesk/tickets/{opened['id']}", headers=staff).json()["comments"] == []  # the internal note is HR's
    reply = post(client, hr, f"/helpdesk/tickets/{opened['id']}/comments", {"body": "Sorted, a refund is on its way."}).json()
    assert [c["internal"] for c in reply["comments"]] == [True, False]
    assert len(client.get(f"/api/v1/helpdesk/tickets/{opened['id']}", headers=staff).json()["comments"]) == 1

    assert client.patch(f"/api/v1/helpdesk/tickets/{opened['id']}", json={"status": "Resolved"}, headers=hr).status_code == 422  # say how first
    solved = client.patch(f"/api/v1/helpdesk/tickets/{opened['id']}", json={"status": "Resolved", "resolution": "Deduction reversed."}, headers=hr).json()
    assert solved["status"] == "Resolved" and solved["resolved_at"]
    assert client.patch(f"/api/v1/helpdesk/tickets/{opened['id']}", json={"status": "In Progress"}, headers=staff).status_code == 403
    assert client.patch(f"/api/v1/helpdesk/tickets/{opened['id']}", json={"status": "Closed"}, headers=staff).json()["status"] == "Closed"
    assert post(client, staff, f"/helpdesk/tickets/{opened['id']}/comments", {"body": "thanks"}).status_code == 409
    summary = client.get("/api/v1/helpdesk/summary", headers=hr).json()
    assert summary["counts"]["Closed"] == 1 and summary["total"] == 1
    assert client.get("/api/v1/helpdesk/summary", headers=staff).status_code == 403


def test_grievances_are_confidential_and_private_to_their_author(client, auth, db, people):
    staff, hr = auth("employee"), auth("hr_admin")
    made = post(client, staff, "/helpdesk/tickets", {"category": "Grievance / Complaint", "subject": "Treatment by a colleague", "description": "Details of what happened."}).json()
    assert made["confidential"] is True
    assert client.get(f"/api/v1/helpdesk/tickets/{made['id']}", headers=hr).status_code == 200
    other = post(client, auth("developer"), "/helpdesk/tickets", {"category": "Other", "subject": "Dev question", "description": "Something."})
    assert other.status_code == 403  # developers have no Help Desk access
    assert client.get(f"/api/v1/helpdesk/tickets/{made['id']}", headers=auth("developer")).status_code == 404
    assert post(client, staff, "/helpdesk/tickets", {"category": "Nonsense", "subject": "abc", "description": "def"}).status_code == 422

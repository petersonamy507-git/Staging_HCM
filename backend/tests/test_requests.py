URL = "/api/v1/requests/employee-transfer"


def create(client, headers, **data):
    return client.post(URL, json={"data": {"employee": "Test Employee", **data}}, headers=headers)


def test_employee_can_submit_and_only_sees_own(client, auth):
    mine = create(client, auth("employee"), description="Move me")
    assert mine.status_code == 201
    body = mine.json()
    assert body["status"] == "Pending" and body["mine"] is True
    assert body["data"]["addedBy"] == "Employee" and body["data"]["approvals"] == []

    create(client, auth("hr_admin"), description="HR's own")
    seen = client.get(URL, headers=auth("employee")).json()
    assert seen["total"] == 1 and seen["items"][0]["data"]["description"] == "Move me"
    everything = client.get(URL, headers=auth("hr_admin")).json()
    assert everything["total"] == 2
    assert sorted(item["mine"] for item in everything["items"]) == [False, True]


def test_client_cannot_forge_requester_or_status(client, auth, people):
    response = create(client, auth("employee"), requesterId=9999, status="Approved", addedBy="Somebody Else", approvals=[{"by": "x"}])
    data = response.json()["data"]
    assert data["requesterId"] == people["users"]["employee"].id
    assert data["status"] == "Pending" and data["addedBy"] == "Employee" and data["approvals"] == []


def test_employee_cannot_approve_but_can_cancel_own(client, auth):
    request_id = create(client, auth("employee")).json()["id"]
    decide = f"{URL}/{request_id}/decision"
    denied = client.patch(decide, json={"decision": "Approved"}, headers=auth("employee"))
    assert denied.status_code == 403
    cancelled = client.patch(decide, json={"decision": "Cancelled"}, headers=auth("employee"))
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "Cancelled"
    again = client.patch(decide, json={"decision": "Approved"}, headers=auth("hr_admin"))
    assert again.status_code == 409


def test_hr_decides_and_trail_is_recorded(client, auth):
    request_id = create(client, auth("employee")).json()["id"]
    decided = client.patch(f"{URL}/{request_id}/decision", json={"decision": "Approved", "remark": "ok"}, headers=auth("hr_admin"))
    assert decided.status_code == 200
    data = decided.json()["data"]
    assert data["status"] == "Approved"
    assert [(step["by"], step["status"], step["remark"]) for step in data["approvals"]] == [("Hr Admin", "Approved", "ok")]
    pending = client.get(f"{URL}?state=Pending", headers=auth("hr_admin")).json()
    assert pending["total"] == 0


def test_only_requester_can_cancel_and_nobody_approves_own(client, auth):
    hr_request = create(client, auth("hr_admin")).json()["id"]
    assert client.patch(f"{URL}/{hr_request}/decision", json={"decision": "Approved"}, headers=auth("hr_admin")).status_code == 403
    assert client.patch(f"{URL}/{hr_request}/decision", json={"decision": "Cancelled"}, headers=auth("super_admin")).status_code == 403
    assert client.patch(f"{URL}/{hr_request}/decision", json={"decision": "Approved"}, headers=auth("super_admin")).status_code == 200


def test_employee_cannot_touch_someone_elses_request(client, auth):
    hr_request = create(client, auth("hr_admin")).json()["id"]
    assert client.patch(f"{URL}/{hr_request}/decision", json={"decision": "Cancelled"}, headers=auth("employee")).status_code == 404


def test_developer_is_read_only_and_screen_names_are_validated(client, auth):
    assert client.get(URL, headers=auth("developer")).status_code == 403
    assert create(client, auth("developer")).status_code == 403
    assert client.get("/api/v1/requests/Bad_Name!", headers=auth("hr_admin")).status_code == 404
    assert client.get(URL).status_code == 401


def test_a_request_without_a_snapshot_shows_the_employees_details_from_the_database(client, auth, db, people):
    """The Employee Details column: blanks of the snapshot (or no snapshot) are filled from the employee's record; a snapshot value that is there stays."""
    from app.models import Employee

    staff = db.get(Employee, people["staff"].id)
    staff.station, staff.city, staff.sub_department = "Head Office", "Karachi", "Payroll"
    db.commit()
    hr = auth("hr_admin")
    client.post(URL, json={"data": {"employeeId": staff.id, "employee": staff.name, "snap": {"city": "Lahore", "station": "--"}}}, headers=hr)
    snap = client.get(URL, headers=hr).json()["items"][0]["data"]["snap"]
    assert snap["city"] == "Lahore" and snap["station"] == "Head Office" and snap["sub"] == "Payroll"


def test_an_uploaded_row_is_approved_at_once_when_the_login_may_approve(client, auth, people, db):
    """Upload Excel: the sheet is the approval for HR, so nobody opens every row; a login that cannot approve still goes through the chain."""
    hr, row = auth("hr_admin"), {"employeeId": people["staff"].id, "values": {"Title": "Late", "Date": "2026-03-05", "Amount": "100", "DeductionType": "Other", "IsTaxable": "No"}}
    made = client.post("/api/v1/requests/deduction", json={"data": row, "uploaded": True}, headers=hr).json()
    assert made["status"] == "Approved" and made["data"]["route"] == []
    assert made["data"]["approvals"][0]["by"] == "Hr Admin" and made["data"]["approvals"][0]["remark"] == "Uploaded from Excel"
    typed = client.post("/api/v1/requests/deduction", json={"data": row}, headers=hr).json()  # added with + Apply for Deduction: approved at once for HR too
    assert typed["status"] == "Approved" and typed["data"]["approvals"][0]["remark"] == "Filed by HR"
    bonus = {"employeeId": people["staff"].id, "values": {"Title": "Eid", "Date": "2026-03-05", "Amount": "1000", "BonusType": "Fixed Amount", "IsTaxable": "No"}}
    assert client.post("/api/v1/requests/bonus", json={"data": bonus}, headers=hr).json()["status"] == "Pending"  # a list not named in APPROVED_WHEN_HR_FILES is not
    allowance = {"employeeId": people["staff"].id, "values": {"Title": "Arrears", "Date": "2026-03-05", "Amount": "50000", "AllowanceType": "Other Arrears", "IsTaxable": "Yes", "TaxPercent": "0", "DaysCount": "0", "UnitsCount": "0"}}
    sheet = client.post("/api/v1/requests/allowance", json={"data": allowance, "uploaded": True}, headers=hr).json()  # an Allowance sheet is approved at once too
    assert sheet["status"] == "Approved" and sheet["data"]["approvals"][0]["remark"] == "Uploaded from Excel"
    attendance ={"employeeId": people["staff"].id, "values": {"AttendanceDate": "2026-03-02", "InTime": "09:00", "OutTime": "18:00"}}
    assert client.post("/api/v1/requests/attendance-request", json={"data": attendance, "uploaded": True}, headers=auth("employee")).json()["status"] == "Pending"  # no approve:request
    people["users"]["hr_admin"].employee_id = people["staff"].id  # a sheet row about the uploader's own record is not approved by the upload
    db.commit()
    assert client.post("/api/v1/requests/deduction", json={"data": row, "uploaded": True}, headers=hr).json()["status"] == "Pending"


def test_an_allowance_added_by_hr_is_approved_at_once_and_an_older_one_can_still_be_approved_by_its_filer(client, auth, people, db, monkeypatch):
    from app.api.v1.endpoints import requests as endpoint

    hr, staff = auth("hr_admin"), people["staff"]
    allowance = {"employeeId": staff.id, "values": {"Title": "Arrears", "Date": "2026-03-05", "Amount": "50000", "AllowanceType": "Other Arrears", "IsTaxable": "Yes"}}
    made = client.post("/api/v1/requests/allowance", json={"data": allowance}, headers=hr).json()
    assert made["status"] == "Approved" and made["data"]["approvals"][0]["remark"] == "Filed by HR"  # added by HR: nothing to approve by hand
    # a request filed before that rule (Pending, by the HR login) is still the filer's to approve
    monkeypatch.setattr(endpoint, "APPROVED_WHEN_HR_FILES", set())
    waiting = client.post("/api/v1/requests/allowance", json={"data": allowance}, headers=hr).json()
    assert waiting["status"] == "Pending" and waiting["can_decide"] is True
    assert client.patch(f"/api/v1/requests/allowance/{waiting['id']}/decision", json={"decision": "Approved"}, headers=hr).json()["status"] == "Approved"
    pay = {"employeeId": staff.id, "values": {"Title": "Late", "Date": "2026-03-05", "Amount": "100", "DeductionType": "Other", "IsTaxable": "No"}}
    still_waiting = client.post("/api/v1/requests/deduction", json={"data": pay}, headers=hr).json()  # a deduction HR filed before it was approved at once: Approve is in its Action menu
    assert still_waiting["status"] == "Pending" and still_waiting["can_decide"] is True
    assert client.patch(f"/api/v1/requests/deduction/{still_waiting['id']}/decision", json={"decision": "Approved"}, headers=hr).json()["status"] == "Approved"
    # another list keeps the old rule: the login that filed it cannot decide it
    bonus = {"employeeId": staff.id, "values": {"Title": "Eid", "Date": "2026-03-05", "Amount": "1000", "BonusType": "Fixed Amount", "IsTaxable": "No"}}
    other = client.post("/api/v1/requests/bonus", json={"data": bonus}, headers=hr).json()
    assert other["can_decide"] is False
    assert client.patch(f"/api/v1/requests/bonus/{other['id']}/decision", json={"decision": "Approved"}, headers=hr).status_code == 403
    # and an allowance about the HR login's own pay is neither approved at once nor theirs to approve
    people["users"]["hr_admin"].employee_id = staff.id
    db.commit()
    own = client.post("/api/v1/requests/allowance", json={"data": {**allowance, "values": {**allowance["values"], "Title": "Mine"}}}, headers=hr).json()
    assert own["status"] == "Pending" and own["can_decide"] is False
    assert client.patch(f"/api/v1/requests/allowance/{own['id']}/decision", json={"decision": "Approved"}, headers=hr).status_code == 403


def test_an_approved_deduction_can_be_deleted_by_hr_only_while_its_payroll_is_not_saved(client, auth, people, db):
    from app.models import Payslip

    hr, row = auth("hr_admin"), {"employeeId": people["staff"].id, "values": {"Title": "Late", "Date": "2026-03-05", "Amount": "100", "DeductionType": "Other", "IsTaxable": "No"}}
    first = client.post("/api/v1/requests/deduction", json={"data": row, "uploaded": True}, headers=hr).json()
    assert first["status"] == "Approved" and first["can_delete"] is True
    assert client.delete(f"/api/v1/requests/deduction/{first['id']}", headers=auth("employee")).status_code == 403  # not HR
    second = client.post("/api/v1/requests/deduction", json={"data": {**row, "values": {**row["values"], "Title": "Again"}}, "uploaded": True}, headers=hr).json()
    db.add(Payslip(employee_id=people["staff"].id, year=2026, month=3, payslip_type="Salary", status="Pending", payroll_setup="x"))
    db.commit()  # the payroll of March is saved now
    listed = {item["id"]: item for item in client.get("/api/v1/requests/deduction", headers=hr).json()["items"]}
    assert listed[second["id"]]["can_delete"] is False and listed[second["id"]]["held_by"] == "March 2026"  # no Delete in the menu, and the menu says which payroll holds it
    refused = client.delete(f"/api/v1/requests/deduction/{second['id']}", headers=hr)
    assert refused.status_code == 409 and "already saved" in refused.json()["detail"]
    db.query(Payslip).delete()
    db.commit()  # unsaved again
    assert client.delete(f"/api/v1/requests/deduction/{second['id']}", headers=hr).status_code == 204
    assert client.delete(f"/api/v1/requests/deduction/{first['id']}", headers=auth("super_admin")).status_code == 204  # the system administrator too


def test_hr_can_cancel_a_payroll_request_and_a_saved_payroll_only_holds_approved_ones(client, auth, people, db, monkeypatch):
    """Cancel in the Action menu for HR (also after approval, while the payroll is not saved); once it is saved only an approved request is held: waiting, rejected and cancelled ones can still go."""
    from app.api.v1.endpoints import requests as endpoint
    from app.models import Payslip

    monkeypatch.setattr(endpoint, "APPROVED_WHEN_HR_FILES", set())  # so that what HR types in stays waiting for the checks below
    hr, boss, url = auth("hr_admin"), auth("super_admin"), "/api/v1/requests/deduction"

    def row(title, **extra):
        return {"data": {"employeeId": people["staff"].id, "values": {"Title": title, "Date": "2026-03-05", "Amount": "100", "DeductionType": "Other", "IsTaxable": "No"}}, **extra}

    approved = client.post(url, json=row("A", uploaded=True), headers=hr).json()
    waiting = client.post(url, json=row("W"), headers=hr).json()
    rejected = client.post(url, json=row("R"), headers=hr).json()
    assert client.patch(f"{url}/{rejected['id']}/decision", json={"decision": "Rejected", "remark": "no"}, headers=boss).json()["status"] == "Rejected"
    assert approved["can_cancel"] is True and waiting["can_cancel"] is True
    assert client.patch(f"{url}/{approved['id']}/decision", json={"decision": "Cancelled"}, headers=auth("employee")).status_code == 404  # an employee cannot even see it
    cancelled = client.patch(f"{url}/{approved['id']}/decision", json={"decision": "Cancelled"}, headers=hr).json()
    assert cancelled["status"] == "Cancelled" and cancelled["data"]["approvals"][-1]["status"] == "Cancelled" and cancelled["can_cancel"] is False
    assert client.patch(f"{url}/{approved['id']}/decision", json={"decision": "Cancelled"}, headers=hr).status_code == 409  # already cancelled

    again = client.post(url, json=row("B", uploaded=True), headers=hr).json()
    db.add(Payslip(employee_id=people["staff"].id, year=2026, month=3, payslip_type="Salary", status="Pending", payroll_setup="x"))
    db.commit()  # the payroll of March is saved
    items = {item["id"]: item for item in client.get(url, headers=hr).json()["items"]}
    assert items[again["id"]]["can_cancel"] is False and items[again["id"]]["can_delete"] is False  # approved: the saved payroll holds it
    refused = client.patch(f"{url}/{again['id']}/decision", json={"decision": "Cancelled"}, headers=hr)
    assert refused.status_code == 409 and "already saved" in refused.json()["detail"]
    for free in (waiting, rejected, approved):  # waiting, rejected and cancelled requests are in no payslip
        assert items[free["id"]]["can_delete"] is True
        assert client.delete(f"{url}/{free['id']}", headers=hr).status_code == 204
    assert client.delete(f"{url}/{again['id']}", headers=hr).status_code == 409

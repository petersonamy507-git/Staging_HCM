API = "/api/v1"


def test_department_crud_and_unique_name(client, auth):
    hr = auth("hr_admin")
    created = client.post(f"{API}/departments", json={"name": "Legal", "code": "L1"}, headers=hr)
    assert created.status_code == 201
    dept_id = created.json()["id"]
    assert client.post(f"{API}/departments", json={"name": "legal"}, headers=hr).status_code == 409
    assert client.put(f"{API}/departments/{dept_id}", json={"name": "Legal Affairs", "code": "L2"}, headers=hr).json()["name"] == "Legal Affairs"
    assert [d["name"] for d in client.get(f"{API}/departments", headers=hr).json()] == ["Legal Affairs"]
    assert client.delete(f"{API}/departments/{dept_id}", headers=hr).status_code == 204
    assert client.delete(f"{API}/departments/{dept_id}", headers=hr).status_code == 404


def test_department_head_description_and_audit_names(client, auth):
    hr = auth("hr_admin")
    created = client.post(f"{API}/departments", json={"name": "Finance", "code": "F1", "head": "Sana Iqbal", "description": "Accounts"}, headers=hr).json()
    assert created["head"] == "Sana Iqbal" and created["description"] == "Accounts"
    assert created["created_by"] and created["modified_by"] == ""
    updated = client.put(f"{API}/departments/{created['id']}", json={"name": "Finance", "code": "F1", "is_active": False}, headers=hr).json()
    assert updated["is_active"] is False and updated["modified_by"] == created["created_by"] and updated["head"] == ""


def test_department_with_employees_cannot_be_deleted(client, auth):
    hr = auth("hr_admin")
    dept = client.post(f"{API}/departments", json={"name": "Ops"}, headers=hr).json()
    emp = client.post(f"{API}/employees", json={"code": "9", "name": "Ops Person", "department_id": dept["id"]}, headers=hr)
    assert emp.status_code == 201
    assert emp.json()["department_name"] == "Ops"
    assert client.delete(f"{API}/departments/{dept['id']}", headers=hr).status_code == 409


def test_employee_validation_and_duplicates(client, auth):
    hr = auth("hr_admin")
    assert client.post(f"{API}/employees", json={"code": "", "name": "X"}, headers=hr).status_code == 422
    assert client.post(f"{API}/employees", json={"code": "7", "name": "Seven", "account_status": "Gone"}, headers=hr).status_code == 422
    assert client.post(f"{API}/employees", json={"code": "7", "name": "Seven", "department_id": 999}, headers=hr).status_code == 422
    assert client.post(f"{API}/employees", json={"code": "7", "name": "Seven"}, headers=hr).status_code == 201
    assert client.post(f"{API}/employees", json={"code": "7", "name": "Again"}, headers=hr).status_code == 409


def test_employee_search_filter_and_pagination(client, auth):
    hr = auth("hr_admin")
    for index in range(6):
        client.post(f"{API}/employees", json={"code": f"500{index}", "name": f"Person {'ABCDEF'[index]}"}, headers=hr)
    page = client.get(f"{API}/employees?q=Person&size=4&page=1", headers=hr).json()
    assert page["total"] == 6 and len(page["items"]) == 4
    second = client.get(f"{API}/employees?q=Person&size=4&page=2", headers=hr).json()
    assert len(second["items"]) == 2
    assert client.get(f"{API}/employees?q=5003", headers=hr).json()["total"] == 1
    assert client.get(f"{API}/employees?size=0", headers=hr).status_code == 422


def test_inactive_keeps_the_employee_in_the_lists(client, auth, people):
    hr = auth("hr_admin")
    target = people["other"].id
    assert client.patch(f"{API}/employees/{target}/flags", json={"account_status": "Inactive"}, headers=hr).status_code == 200
    still = client.get(f"{API}/employees/{target}", headers=hr).json()
    assert still["account_status"] == "Inactive"
    inactive = client.get(f"{API}/employees?account_status=Inactive", headers=hr).json()
    assert [e["id"] for e in inactive["items"]] == [target]


def test_employee_role_can_read_but_not_write(client, auth):
    emp = auth("employee")
    assert client.get(f"{API}/employees", headers=emp).status_code == 200
    assert client.post(f"{API}/employees", json={"code": "26", "name": "Zed"}, headers=emp).status_code == 403
    assert client.post(f"{API}/departments", json={"name": "Nope"}, headers=emp).status_code == 403
    assert client.post(f"{API}/announcements", json={"title": "t", "description": "d", "start_date": "2026-01-01", "end_date": "2026-01-02"}, headers=emp).status_code == 403


def test_announcement_flow(client, auth):
    hr = auth("hr_admin")
    body = {"title": "Picnic", "kind": "News", "description": "Bring water", "start_date": "2026-09-02", "end_date": "2026-09-04", "exempted": ["A B"]}
    created = client.post(f"{API}/announcements", json=body, headers=hr)
    assert created.status_code == 201
    assert created.json()["added_by"] == "Hr Admin"
    bad = client.post(f"{API}/announcements", json={**body, "end_date": "2026-09-01"}, headers=hr)
    assert bad.status_code == 422
    ann_id = created.json()["id"]
    assert client.put(f"{API}/announcements/{ann_id}", json={**body, "title": "Picnic Day"}, headers=hr).json()["title"] == "Picnic Day"
    assert len(client.get(f"{API}/announcements?kind=News", headers=hr).json()) == 1
    assert client.get(f"{API}/announcements?kind=Other", headers=hr).json() == []
    assert client.delete(f"{API}/announcements/{ann_id}", headers=hr).status_code == 204


def test_poll_status_changes(client, auth):
    hr = auth("hr_admin")
    poll = client.post(f"{API}/polls", json={"title": "Lunch", "options": ["a", "b"]}, headers=hr).json()
    assert poll["status"] == "Open"
    closed = client.patch(f"{API}/polls/{poll['id']}/status", json={"status": "Closed"}, headers=hr)
    assert closed.json()["status"] == "Closed"
    assert client.patch(f"{API}/polls/{poll['id']}/status", json={"status": "Maybe"}, headers=hr).status_code == 422
    assert [p["id"] for p in client.get(f"{API}/polls?status=Open", headers=hr).json()] == []


def test_employee_values_are_checked_and_the_creator_is_kept(client, auth, people):
    hr = auth("hr_admin")
    post = lambda **body: client.post(f"{API}/employees", json=body, headers=hr)  # noqa: E731
    assert post(code="AB-12", name="Letters Code").status_code == 422  # codes are numbers
    assert post(code="5100", name="Name 2").status_code == 422  # names have no digits
    assert post(code="5100", name="Mobile Bad", profile={"MobileNo": "0300ABC1234"}).status_code == 422
    assert post(code="5100", name="Too Young", birthday="2015-01-01").status_code == 422  # under 18
    made = post(code="5100", name="Grown Up", birthday="1999-05-20", cnic="4210112345671", profile={"FirstName": "Grown", "LastName": "Up", "MobileNo": "0300-1234567"})
    assert made.status_code == 201, made.text
    assert made.json()["cnic"] == "42101-1234567-1"  # dashes put in
    assert made.json()["created_by"] == "Hr Admin" and made.json()["modified_by"] == "Hr Admin"
    body = {**{k: made.json()[k] for k in ("code", "name", "cnic", "birthday", "account_status")}, "profile": {}}
    updated = client.put(f"{API}/employees/{made.json()['id']}", json={**body, "code": "51-00"}, headers=auth("super_admin")).json()
    assert updated["code"] == "51-00" and updated["modified_by"] == "Super Admin" and updated["created_by"] == "Hr Admin"
    assert client.put(f"{API}/employees/{made.json()['id']}", json={**body, "code": "X1"}, headers=hr).status_code == 422


def test_send_credentials_by_email_needs_a_mail_server(client, auth, db, people, monkeypatch):
    from app.services import mailer

    hr = auth("hr_admin")
    staff = people["staff"]
    staff.username = "staff@example.com"
    db.commit()
    refused = client.post(f"{API}/employees/password-links/email", json={"employee_ids": [staff.id], "origin": "http://localhost:5173"}, headers=hr)
    assert refused.status_code == 422 and "not set up" in refused.json()["detail"]
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mailer, "enabled", lambda db=None: True)
    monkeypatch.setattr(mailer, "queue", lambda session, to, subject, body: sent.append((to, subject, body)))
    done = client.post(f"{API}/employees/password-links/email", json={"employee_ids": [staff.id], "origin": "http://localhost:5173"}, headers=hr).json()
    assert done == {"sent": 1, "skipped": 0, "email_enabled": True}
    assert sent[0][0] == "staff@example.com" and "http://localhost:5173/setup-password?token=" in sent[0][2]  # the existing login of E-1, which follows the User Name


def test_an_employee_login_sees_only_themselves_and_their_reporting_line(client, auth, db, people):
    from app.models import Employee
    team = Employee(code="E-3", name="Team Member", reports_to="Test Employee (E-1)")
    deeper = Employee(code="E-4", name="Deeper Member", reports_to="Team Member (E-3)")
    db.add_all([team, deeper])
    db.commit()
    mine = {row["code"] for row in client.get("/api/v1/employees", params={"size": 200}, headers=auth("employee")).json()["items"]}
    assert mine == {"E-1", "E-3", "E-4"}  # not E-2, the colleague who is not in the reporting line
    other = people["other"]
    assert client.get(f"/api/v1/employees/{other.id}", headers=auth("employee")).status_code == 404
    assert client.get(f"/api/v1/employees/{team.id}", headers=auth("employee")).status_code == 200
    everyone = {row["code"] for row in client.get("/api/v1/employees", params={"size": 200}, headers=auth("hr_admin")).json()["items"]}
    assert {"E-1", "E-2", "E-3", "E-4"} <= everyone

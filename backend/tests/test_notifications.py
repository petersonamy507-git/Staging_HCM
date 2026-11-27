"""The bell: who is told about requests, decisions, announcements and payslips, and read state."""

from app.services import notifications as service, scope
from tests.test_entity_rights import limit, staff_of
from tests.test_payroll import configure, salary


def inbox(client, headers, **params):
    return client.get("/api/v1/notifications", params=params, headers=headers).json()


def test_request_notifies_hr_then_the_requester_hears_the_decision(client, auth, people):
    staff, hr = auth("employee"), auth("hr_admin")
    created = client.post("/api/v1/requests/exemption-request", json={"data": {"employeeId": people["staff"].id, "values": {"Date": "2026-03-02", "FlagType": "Late"}}}, headers=staff).json()
    seen = inbox(client, hr)
    assert seen["unread"] >= 1 and seen["items"][0]["audience"] == "approver" and seen["items"][0]["screen"] == "exemption-request"
    assert inbox(client, staff)["unread"] == 0  # you are not told about your own request

    client.patch(f"/api/v1/requests/exemption-request/{created['id']}/decision", json={"decision": "Rejected", "remark": "Not covered"}, headers=hr)
    heard = inbox(client, staff)["items"][0]
    assert "rejected" in heard["title"] and "Not covered" in heard["body"] and heard["audience"] == "requester" and heard["ref_id"] == created["id"]


def test_read_state_and_privacy(client, auth, people):
    staff, hr = auth("employee"), auth("hr_admin")
    client.post("/api/v1/requests/exemption-request", json={"data": {"employeeId": people["staff"].id, "values": {"Date": "2026-03-02", "FlagType": "Late"}}}, headers=staff)
    first = inbox(client, hr)["items"][0]
    assert client.post(f"/api/v1/notifications/{first['id']}/read", headers=staff).status_code == 404  # someone else's
    assert client.post(f"/api/v1/notifications/{first['id']}/read", headers=hr).status_code == 200
    assert inbox(client, hr)["unread"] == 0 or inbox(client, hr)["items"][0]["is_read"]
    client.post("/api/v1/requests/exemption-request", json={"data": {"employeeId": people["staff"].id, "values": {"Date": "2026-03-03", "FlagType": "Late"}}}, headers=staff)
    assert inbox(client, hr)["unread"] >= 1
    assert client.post("/api/v1/notifications/read-all", headers=hr).json()["changed"] >= 1
    assert inbox(client, hr)["unread"] == 0
    assert client.get("/api/v1/notifications").status_code == 401


def test_announcements_reach_everyone_and_payslips_reach_the_employee(client, auth, db, people):
    hr = auth("super_admin")
    client.post("/api/v1/announcements", json={"title": "Picnic", "kind": "News", "description": "Friday", "start_date": "2026-03-01", "end_date": "2026-03-05"}, headers=hr)
    assert "Picnic" in inbox(client, auth("employee"))["items"][0]["title"]

    configure(db)
    salary(client, hr, people["staff"].id)
    client.post("/api/v1/payroll/run", json={"year": 2026, "month": 3}, headers=hr)
    slip = client.get("/api/v1/payroll/payslips", params={"code": "E-1"}, headers=hr).json()["items"][0]
    client.post("/api/v1/payroll/payslips/decision", json={"ids": [slip["id"]], "decision": "Approved"}, headers=hr)
    assert "payslip" in inbox(client, auth("employee"))["items"][0]["title"].lower()


def test_hr_hears_only_about_its_own_entities_and_an_employee_only_about_themself(client, auth, db, people):
    boss, jd, ink, _ = staff_of(db, people)  # the hr_admin login is the JD Tech manager
    people["staff"].employee_group = "Ink Blaze"
    db.commit()
    staff, hr, top = auth("employee"), auth("hr_admin"), auth("super_admin")

    def ask(day):
        return client.post("/api/v1/requests/exemption-request", json={"data": {"employeeId": people["staff"].id, "values": {"Date": day, "FlagType": "Late"}}}, headers=staff).json()

    ask("2026-03-02")  # HR has All Entities: it hears
    assert inbox(client, hr)["unread"] == 1
    limit(client, auth, boss, "JD Tech")
    assert inbox(client, hr) == {"items": [], "unread": 0}  # what it was told before is for another entity now: hidden
    before = inbox(client, top)["unread"]
    ask("2026-03-03")  # an Ink Blaze employee asks: the JD Tech HR is not told, HR with All Entities is
    assert inbox(client, hr) == {"items": [], "unread": 0}
    assert inbox(client, top)["unread"] == before + 1
    limit(client, auth, boss, "JD Tech", "Ink Blaze")
    created = ask("2026-03-04")
    seen = inbox(client, hr)
    assert seen["unread"] == 2 and seen["items"][0]["ref_id"] == created["id"]  # the first one and this one; never the one in between

    # an announcement by a limited HR reaches its own entities only; nobody reads somebody else's bell
    limit(client, auth, boss, "JD Tech")
    hears = lambda headers: [item["title"] for item in inbox(client, headers)["items"] if item["kind"] == "announcement"]
    service.announced(db, "JD only", scoped(db, people["users"]["hr_admin"]))
    db.commit()
    assert hears(staff) == [] and hears(top) == []
    assert all(item["kind"] != "request" for item in inbox(client, staff)["items"])  # the employee is never told about requests waiting for HR


def scoped(db, user):
    scope.install(db, user)
    db.info.pop(scope.KEY, None)  # keep the test session itself unlimited
    return user


def test_rejecting_needs_a_reason(client, auth, people):
    staff, hr = auth("employee"), auth("hr_admin")
    created = client.post("/api/v1/requests/exemption-request", json={"data": {"employeeId": people["staff"].id, "values": {"Date": "2026-03-02", "FlagType": "Late"}}}, headers=staff).json()
    path = f"/api/v1/requests/exemption-request/{created['id']}/decision"
    assert client.patch(path, json={"decision": "Rejected"}, headers=hr).status_code == 422
    assert client.patch(path, json={"decision": "Rejected", "remark": "   "}, headers=hr).status_code == 422
    done = client.patch(path, json={"decision": "Rejected", "remark": "Out of policy"}, headers=hr).json()
    assert done["status"] == "Rejected" and done["data"]["approvals"][-1]["remark"] == "Out of policy"

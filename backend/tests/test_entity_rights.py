"""Entity Rights: a login limited to some entities (employee groups) sees and changes only those, and the template "Complete but no Organization Edit rights"."""

from sqlalchemy import select

from app.core.permissions import COMPLETE_NO_ORGANIZATION_EDIT
from app.models import AttendanceDay, Employee, LeaveRequest, ListRecord, User
from app.services import access
from datetime import date

API = "/api/v1"
TEMPLATE = "Complete but no Organization Edit rights"


def staff_of(db, people):
    """A manager of JD Tech (login: the hr_admin user) and three employees: two in JD Tech and Ink Blaze, one in Zenium."""
    boss = Employee(code="M-1", name="JD Manager", employee_group="JD Tech", role_name=TEMPLATE)
    jd = Employee(code="J-1", name="Jd Worker", employee_group="JD Tech")
    ink = Employee(code="I-1", name="Ink Worker", employee_group="Ink Blaze")
    zen = Employee(code="Z-1", name="Zenium Worker", employee_group="Zenium")
    db.add_all([boss, jd, ink, zen])
    db.flush()
    people["users"]["hr_admin"].employee_id = boss.id
    db.commit()
    return boss, jd, ink, zen


def limit(client, auth, employee, *entities):
    return client.put(f"{API}/access/employees/{employee.id}/entities", json={"entities": list(entities)}, headers=auth("super_admin"))


def names(response):
    return sorted(item["name"] for item in response.json()["items"])


def test_the_template_is_everything_but_the_organization_menu_and_the_administration_edits():
    assert TEMPLATE in access.BUILT_IN
    perms = access.default_permissions(TEMPLATE)
    assert perms == set(COMPLETE_NO_ORGANIZATION_EDIT)
    assert {"read:record", "read:setting", "read:audit", "read:access", "write:employee", "approve:payroll", "approve:leave", "write:leave", "delete:employee"} <= perms
    assert not {"write:record", "delete:record", "write:setting", "write:announcement", "write:poll", "approve:record", "write:access", "write:user"} & perms


def test_a_login_with_the_template_cannot_edit_the_organization_but_can_do_the_rest(client, auth, db, people):
    staff_of(db, people)
    hr = auth("hr_admin")
    assert client.get(f"{API}/records/catalog-shift", headers=hr).status_code == 200
    assert client.post(f"{API}/records/catalog-shift", json={"cells": ["Day"]}, headers=hr).status_code == 403
    assert client.post(f"{API}/departments", json={"name": "Legal"}, headers=hr).status_code == 201  # departments are on the Employee menu, not the Organization one
    assert client.put(f"{API}/settings/company", json={"values": {}}, headers=hr).status_code == 403
    assert client.get(f"{API}/audit-logs", headers=hr).status_code == 200
    assert client.post(f"{API}/access/templates", json={"name": "Mine"}, headers=hr).status_code == 403
    created = client.post(f"{API}/employees", json={"name": "New Hire", "employee_group": "JD Tech"}, headers=hr)
    assert created.status_code == 201


def test_entity_rights_are_set_per_employee_and_shown_back(client, auth, db, people):
    boss, *_ = staff_of(db, people)
    done = limit(client, auth, boss, "JD Tech", "Ink Blaze")
    assert done.status_code == 200 and done.json()["entities"] == ["Ink Blaze", "JD Tech"]
    assert client.get(f"{API}/access/employees/{boss.id}", headers=auth("super_admin")).json()["entities"] == ["Ink Blaze", "JD Tech"]
    assert client.get(f"{API}/access/entities", headers=auth("super_admin")).json()["entities"] == ["Ink Blaze", "JD Tech", "Zenium"]
    assert limit(client, auth, boss, "Nowhere Ltd").status_code == 422
    assert client.put(f"{API}/access/employees/{boss.id}/entities", json={"entities": ["JD Tech"]}, headers=auth("employee")).status_code == 403
    assert limit(client, auth, boss).json()["entities"] == []  # none chosen = All Entities
    assert db.scalar(select(ListRecord)) is None


def test_a_limited_login_sees_only_its_entities(client, auth, db, people):
    boss, jd, ink, zen = staff_of(db, people)
    hr = auth("hr_admin")
    everybody = client.get(f"{API}/employees", params={"size": 200}, headers=hr).json()["total"]
    assert everybody >= 5
    assert limit(client, auth, boss, "JD Tech").status_code == 200
    seen = client.get(f"{API}/employees", params={"size": 200}, headers=hr)
    assert names(seen) == sorted(["Jd Worker", "JD Manager"])
    assert seen.json()["total"] == 2
    assert client.get(f"{API}/employees/{jd.id}", headers=hr).status_code == 200
    assert client.get(f"{API}/employees/{ink.id}", headers=hr).status_code == 404
    assert client.put(f"{API}/employees/{ink.id}", json={"code": "I-1", "name": "Hacked", "employee_group": "Ink Blaze"}, headers=hr).status_code == 404
    limit(client, auth, boss, "JD Tech", "Zenium")
    assert names(client.get(f"{API}/employees", params={"size": 200}, headers=hr)) == sorted(["Jd Worker", "JD Manager", "Zenium Worker"])
    limit(client, auth, boss)
    assert client.get(f"{API}/employees", params={"size": 200}, headers=hr).json()["total"] == everybody  # All Entities again


def test_everything_that_belongs_to_other_entities_is_hidden_too(client, auth, db, people):
    boss, jd, ink, _ = staff_of(db, people)
    for worker in (jd, ink):
        db.add(LeaveRequest(employee_id=worker.id, leave_type="Annual Leave", from_date="2026-12-01", to_date="2026-12-02", reason="", status="Pending"))
        db.add(AttendanceDay(employee_id=worker.id, day=date(2026, 3, 2), time_in="09:00", time_out="18:00", source="device"))
    db.commit()
    hr = auth("hr_admin")
    assert client.get(f"{API}/leave-requests", headers=hr).json()["total"] == 2
    limit(client, auth, boss, "JD Tech")
    leave = client.get(f"{API}/leave-requests", headers=hr).json()
    assert leave["total"] == 1 and [row["employee_id"] for row in leave["items"]] == [jd.id]
    assert client.get(f"{API}/leave-requests", params={"employee_id": ink.id}, headers=hr).json()["total"] == 0


def test_requests_and_payroll_lists_of_other_entities_are_hidden(client, auth, db, people):
    boss, jd, ink, _ = staff_of(db, people)
    for worker in (jd, ink):
        db.add(ListRecord(screen="req:leave-request", status="Pending", cells=[{"employeeId": worker.id, "requesterId": 1, "values": {}}]))
        db.add(ListRecord(screen="payroll-opening-pf", cells=[f"{worker.name} ({worker.code})", "1000"]))
    db.commit()
    hr = auth("hr_admin")
    assert client.get(f"{API}/requests/leave-request", headers=hr).json()["total"] == 2
    assert client.get(f"{API}/records/payroll-opening-pf", headers=hr).json()["total"] == 2
    limit(client, auth, boss, "JD Tech")
    shown = client.get(f"{API}/requests/leave-request", headers=hr).json()
    assert [row["data"]["employeeId"] for row in shown["items"]] == [jd.id]
    records = client.get(f"{API}/records/payroll-opening-pf", headers=hr).json()
    assert [row["cells"][0] for row in records["items"]] == ["Jd Worker (J-1)"]


def test_a_limited_login_cannot_add_or_move_an_employee_into_another_entity(client, auth, db, people):
    boss, jd, *_ = staff_of(db, people)
    limit(client, auth, boss, "JD Tech")
    hr = auth("hr_admin")
    assert client.post(f"{API}/employees", json={"name": "Elsewhere", "employee_group": "Zenium"}, headers=hr).status_code == 403
    assert client.post(f"{API}/employees", json={"name": "At Home", "employee_group": "JD Tech"}, headers=hr).status_code == 201
    moved = client.put(f"{API}/employees/{jd.id}", json={"code": "J-1", "name": "Jd Worker", "employee_group": "Zenium"}, headers=hr)
    assert moved.status_code == 403
    assert db.scalar(select(Employee.employee_group).where(Employee.id == jd.id)) == "JD Tech"


def test_a_limited_login_can_hand_out_only_its_own_entities(client, auth, db, people):
    boss, jd, ink, zen = staff_of(db, people)
    # the manager may manage roles in this test: its template gets write:access, then it is limited to two entities
    client.put(f"{API}/access/templates/{TEMPLATE}", json={"permissions": sorted(access.default_permissions(TEMPLATE) | {"write:access"})}, headers=auth("super_admin"))
    limit(client, auth, boss, "JD Tech", "Ink Blaze")
    hr = auth("hr_admin")
    assert client.put(f"{API}/access/employees/{jd.id}/entities", json={"entities": ["JD Tech"]}, headers=hr).status_code == 200
    assert client.put(f"{API}/access/employees/{jd.id}/entities", json={"entities": ["Zenium"]}, headers=hr).status_code == 422
    assert client.put(f"{API}/access/employees/{jd.id}/entities", json={"entities": []}, headers=hr).status_code == 403  # not All Entities
    assert client.put(f"{API}/access/employees/{zen.id}/entities", json={"entities": ["JD Tech"]}, headers=hr).status_code == 404


def test_system_logs_of_a_limited_login_show_only_its_entities(client, auth, db, people):
    boss, jd, ink, _ = staff_of(db, people)
    for email, worker in (("employee@example.com", jd), ("finance@example.com", ink)):
        user = db.scalar(select(User).where(User.email == email))
        user.employee_id = worker.id
    db.commit()
    for role in ("employee", "finance"):
        auth(role)
    limit(client, auth, boss, "JD Tech")
    rows = client.get(f"{API}/system-logs/data", headers=auth("hr_admin")).json()["rows"]
    assert rows and {row["userName"] for row in rows} <= {"Employee", "Hr Admin"}
    assert "Finance" not in {row["userName"] for row in rows}
    assert {person["name"] for person in client.get(f"{API}/system-logs/options", headers=auth("hr_admin")).json()["people"]} <= {"Employee", "Hr Admin"}


def test_a_limited_login_is_never_offered_or_allowed_a_code_or_cnic_that_another_entity_holds(client, auth, db, people):
    boss, jd, ink, zen = staff_of(db, people)
    ink.code, ink.cnic = "300112", "42101-1234567-1"
    db.add(Employee(code="300111", name="Newest Worker", employee_group="Ink Blaze"))  # the newest employee is out of the login's sight: the series continues after it
    db.commit()
    assert limit(client, auth, boss, "JD Tech").status_code == 200
    hr = auth("hr_admin")
    assert client.get(f"{API}/employees/{ink.id}", headers=hr).status_code == 404  # really hidden from this login
    offered = client.get(f"{API}/employees/next-code", headers=hr).json()["code"]
    everybody = client.get(f"{API}/employees/next-code", headers=auth("super_admin")).json()["code"]
    assert offered == everybody and offered not in {"300111", "300112"}
    # the code typed (or offered by an old page) is refused as a conflict, not a server error, also for a code only another entity holds
    taken = client.post(f"{API}/employees", json={"code": "300112", "name": "Second Hassan", "employee_group": "JD Tech"}, headers=hr)
    assert taken.status_code == 409 and "code already exists" in taken.json()["detail"]
    clash = client.post(f"{API}/employees", json={"name": "Same Cnic", "employee_group": "JD Tech", "cnic": "42101-1234567-1"}, headers=hr)
    assert clash.status_code == 409 and "another entity" in clash.json()["detail"] and "Ink Worker" not in clash.json()["detail"]  # does not say who
    free = client.post(f"{API}/employees", json={"name": "Fresh Face", "employee_group": "JD Tech"}, headers=hr)
    assert free.status_code == 201 and free.json()["code"] == offered
    assert client.put(f"{API}/employees/{jd.id}", json={"code": "300112", "name": "Jd Worker", "employee_group": "JD Tech"}, headers=hr).status_code == 409

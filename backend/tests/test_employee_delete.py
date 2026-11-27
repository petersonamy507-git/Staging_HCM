"""Employee List > Delete: a soft delete for a login with delete:employee and All Entities; the employee and what belongs to them are hidden everywhere, the rows stay."""

from datetime import date

from sqlalchemy import select

from app.core.security import hash_password
from app.models import AttendanceDay, AuditLog, Employee, Payslip, User
from app.services import employee_delete

API = "/api/v1"


def codes(client, headers):
    return sorted(item["code"] for item in client.get(f"{API}/employees", headers=headers).json()["items"])


def test_delete_hides_the_employee_and_keeps_the_rows(client, auth, db, people):
    target = people["other"]
    db.add_all([AttendanceDay(employee_id=target.id, day=date(2026, 11, 2), status="Present"), Payslip(employee_id=target.id, year=2026, month=10)])
    db.commit()
    admin = auth("super_admin")
    assert client.delete(f"{API}/employees/{target.id}", headers=admin).status_code == 204
    assert codes(client, admin) == ["E-1"]
    assert client.get(f"{API}/employees/{target.id}", headers=admin).status_code == 404
    assert client.put(f"{API}/employees/{target.id}", json={"code": "E-2", "name": "Other Employee"}, headers=admin).status_code == 404
    assert client.delete(f"{API}/employees/{target.id}", headers=admin).status_code == 404
    db.expire_all()
    assert db.scalars(select(Employee.code)).all() == ["E-1"]  # every ORM query leaves the employee out
    assert db.scalars(select(AttendanceDay)).all() == [] and db.scalars(select(Payslip)).all() == []  # and what belongs to them
    table = Employee.__table__.c
    assert db.execute(select(table.is_deleted, table.code).where(table.id == target.id)).one() == (True, f"E-2~{target.id}")  # the row is still there
    seen = select(AttendanceDay).execution_options(include_deleted=True)
    assert len(db.scalars(seen).all()) == 1
    log = db.scalars(select(AuditLog).where(AuditLog.resource == "employee", AuditLog.action == "delete")).one()
    assert log.detail["code"] == "E-2" and log.resource_id == str(target.id)


def test_the_code_and_the_login_email_are_free_again_and_the_login_stops(client, auth, db, people):
    target = people["other"]
    target.code, target.username = "200", "other@example.com"
    db.add(User(email="other@example.com", full_name="Other Employee", password_hash=hash_password("Passw0rd!x"), role="employee", employee_id=target.id))
    db.commit()
    signin = lambda: client.post(f"{API}/auth/login", json={"email": "other@example.com", "password": "Passw0rd!x"})  # noqa: E731
    token = signin().json()["access_token"]
    admin = auth("super_admin")
    assert client.delete(f"{API}/employees/{target.id}", headers=admin).status_code == 204
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401  # the open session ends
    assert signin().status_code in (400, 401, 403)
    made = client.post(f"{API}/employees", json={"code": "200", "name": "New Person", "username": "other@example.com", "login_password": "Passw0rd!y"}, headers=admin)
    assert made.status_code == 201, made.text
    assert codes(client, admin) == ["200", "E-1"]


def test_only_delete_permission_with_all_entities_may_delete(client, auth, db, people):
    boss = Employee(code="M-1", name="Hr Person", employee_group="JD Tech")
    worker = Employee(code="J-1", name="Jd Worker", employee_group="JD Tech")
    db.add_all([boss, worker])
    db.flush()
    people["users"]["hr_admin"].employee_id = boss.id
    db.commit()
    for role in ("employee", "finance", "developer"):
        assert client.delete(f"{API}/employees/{worker.id}", headers=auth(role)).status_code == 403
    hr = auth("hr_admin")
    assert client.get(f"{API}/auth/me", headers=hr).json()["all_entities"] is True
    assert client.put(f"{API}/access/employees/{boss.id}/entities", json={"entities": ["JD Tech"]}, headers=auth("super_admin")).status_code == 200
    assert client.get(f"{API}/auth/me", headers=hr).json()["all_entities"] is False
    assert client.delete(f"{API}/employees/{worker.id}", headers=hr).status_code == 403  # HR limited to an entity, even for an employee of that entity
    assert client.put(f"{API}/access/employees/{boss.id}/entities", json={"entities": []}, headers=auth("super_admin")).status_code == 200
    assert client.delete(f"{API}/employees/{boss.id}", headers=hr).status_code == 422  # not yourself
    assert client.delete(f"{API}/employees/{worker.id}", headers=hr).status_code == 204  # HR with All Entities


def test_hr_cannot_delete_somebody_whose_login_has_more_access(client, auth, db, people):
    people["users"]["super_admin"].employee_id = people["other"].id
    db.commit()
    assert client.delete(f"{API}/employees/{people['other'].id}", headers=auth("hr_admin")).status_code == 403
    assert client.get(f"{API}/auth/me", headers=auth("super_admin")).status_code == 200


def test_restore_brings_the_employee_back(client, auth, db, people):
    target = people["other"].id
    admin = auth("super_admin")
    assert client.delete(f"{API}/employees/{target}", headers=admin).status_code == 204
    db.expire_all()
    assert employee_delete.restore(db, target).code == "E-2"
    db.commit()
    assert codes(client, admin) == ["E-1", "E-2"]
    assert employee_delete.restore(db, target) is None  # nothing to restore twice

"""The hidden developer login: every permission, the Database screen, and nobody else can see it, its log lines or its audit entries."""

from sqlalchemy import select

from app.core.permissions import SYSTEM_DEVELOPER
from app.core.security import hash_password
from app.models import AuditLog, Department, User
from tests.conftest import PASSWORD

API = "/api/v1"


def make_developer(db, email="dev.hidden@example.com"):
    db.add(User(email=email, full_name="Hidden Developer", password_hash=hash_password(PASSWORD), role=SYSTEM_DEVELOPER))
    db.commit()
    return email


def sign_in(client, email):
    response = client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_the_developer_has_every_permission_and_the_administrator_cannot_see_the_login(client, auth, db, people):
    dev = sign_in(client, make_developer(db))
    me = client.get(f"{API}/auth/me", headers=dev).json()
    assert me["role"] == SYSTEM_DEVELOPER and "*" in me["permissions"]
    assert client.get(f"{API}/employees", headers=dev).status_code == 200 and client.get(f"{API}/audit-logs", headers=dev).status_code == 200
    emails = lambda headers: [row["email"] for row in client.get(f"{API}/users", headers=headers).json()]  # noqa: E731
    assert "dev.hidden@example.com" in emails(dev)
    for role in ("super_admin", "hr_admin"):
        assert "dev.hidden@example.com" not in emails(auth(role))


def test_nobody_but_a_developer_can_find_change_or_make_a_developer_login(client, auth, db, people):
    make_developer(db)
    hidden = db.scalar(select(User).where(User.role == SYSTEM_DEVELOPER))
    admin = auth("super_admin")
    assert "dev.hidden@example.com" not in [row["email"] for row in client.get(f"{API}/users", headers=admin).json()]
    assert client.patch(f"{API}/users/{hidden.id}", json={"full_name": "Taken"}, headers=admin).status_code == 404
    assert client.post(f"{API}/users/{hidden.id}/reset-password", json={"new_password": "Another-pass-1"}, headers=admin).status_code == 404
    body = {"email": "new.dev@example.com", "full_name": "New Dev", "password": "Devpass123", "role": SYSTEM_DEVELOPER}
    assert client.post(f"{API}/users", json=body, headers=admin).status_code == 404
    assert client.patch(f"{API}/users/{people['users']['employee'].id}", json={"role": SYSTEM_DEVELOPER}, headers=admin).status_code == 404
    assert db.scalar(select(User).where(User.email == "new.dev@example.com")) is None
    dev = sign_in(client, "dev.hidden@example.com")
    assert client.post(f"{API}/users", json=body, headers=dev).status_code == 201  # a developer can make another


def test_what_the_developer_does_is_not_in_the_audit_or_the_system_logs_of_anybody_else(client, auth, db, people):
    dev = sign_in(client, make_developer(db))
    admin = auth("super_admin")
    assert client.post(f"{API}/departments", json={"name": "Hidden Dept"}, headers=dev).status_code in (200, 201)
    assert client.get(f"{API}/audit-logs", params={"size": 200}, headers=dev).json()["total"] > 0
    seen = client.get(f"{API}/audit-logs", params={"size": 200}, headers=admin).json()["items"]
    hidden_id = db.scalar(select(User.id).where(User.role == SYSTEM_DEVELOPER))
    assert all(row["user_id"] != hidden_id for row in seen)
    for path in ("data", "last-logins"):
        names = [row["userName"] for row in client.get(f"{API}/system-logs/{path}", headers=admin).json()["rows"]]
        assert "Hidden Developer" not in names
        assert "Hidden Developer" in [row["userName"] for row in client.get(f"{API}/system-logs/{path}", headers=dev).json()["rows"]]
    assert "Hidden Developer" not in [person["name"] for person in client.get(f"{API}/system-logs/options", headers=admin).json()["people"]]


def test_the_database_screen_answers_only_the_developer(client, auth, db, people):
    dev = sign_in(client, make_developer(db))
    for role in ("super_admin", "hr_admin", "developer", "employee"):
        assert client.get(f"{API}/developer/tables", headers=auth(role)).status_code == 404, role  # as if it did not exist
    assert client.get(f"{API}/developer/tables").status_code == 401
    listed = {row["name"]: row for row in client.get(f"{API}/developer/tables", headers=dev).json()}
    assert {"users", "employees", "departments", "attendance_days", "audit_logs"} <= set(listed) and listed["users"]["rows"] >= 5
    page = client.get(f"{API}/developer/tables/users", params={"q": "hr_admin"}, headers=dev).json()
    assert page["total"] == 1 and page["rows"][0]["email"] == "hr_admin@example.com"
    assert page["rows"][0]["password_hash"] != hash_password and set(page["rows"][0]["password_hash"]) == {"•"}  # masked
    assert client.get(f"{API}/developer/tables/not_a_table", headers=dev).status_code == 404
    assert client.get(f"{API}/developer/tables/users; drop table users", headers=dev).status_code == 404


def test_the_developer_can_add_change_and_delete_rows_and_every_write_is_audited(client, db, people):
    dev = sign_in(client, make_developer(db))
    made = client.post(f"{API}/developer/tables/departments/rows", json={"values": {"name": "Raw Dept", "description": "made in the database screen"}}, headers=dev)
    assert made.status_code == 201, made.text
    key = made.json()["key"][0]
    changed = client.put(f"{API}/developer/tables/departments/rows", json={"key": {"id": key}, "values": {"name": "Raw Dept 2"}}, headers=dev)
    assert changed.status_code == 200, changed.text
    db.expire_all()
    assert db.get(Department, key).name == "Raw Dept 2"
    assert client.put(f"{API}/developer/tables/departments/rows", json={"key": {"id": 999999}, "values": {"name": "x"}}, headers=dev).status_code == 404
    assert client.put(f"{API}/developer/tables/departments/rows", json={"key": {"id": key}, "values": {"no_such_column": "x"}}, headers=dev).status_code == 422
    assert client.put(f"{API}/developer/tables/users/rows", json={"key": {"id": 1}, "values": {"password_hash": "x"}}, headers=dev).status_code == 422  # hidden columns are not written
    assert client.post(f"{API}/developer/tables/departments/rows/delete", json={"key": {"id": key}}, headers=dev).status_code == 200
    db.expire_all()
    assert db.get(Department, key) is None
    lines = db.scalars(select(AuditLog).where(AuditLog.resource == "database").order_by(AuditLog.id)).all()
    assert [line.action for line in lines] == ["db_insert", "db_update", "db_delete"]
    assert lines[1].detail == {"key": {"id": key}, "columns": ["name"]}  # the column names, never the values


def test_the_api_description_is_for_the_developer_only(client, auth, db, people):
    dev = sign_in(client, make_developer(db))
    described = client.get(f"{API}/developer/openapi", headers=dev)
    assert described.status_code == 200 and "/api/v1/developer/tables" in described.json()["paths"]
    for role in ("super_admin", "employee"):
        assert client.get(f"{API}/developer/openapi", headers=auth(role)).status_code == 404
    assert client.get(f"{API}/developer/openapi").status_code == 401

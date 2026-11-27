"""System logs: sign-ins, sign-outs and what people do, read back by Organization > System Logs (Data Logs and User Last Login)."""

from sqlalchemy import select

from app.core.config import get_settings
from app.models import Department, Employee, SystemLog, User
from app.services import system_log
from tests.conftest import PASSWORD

API = "/api/v1"


def sign_in(client, role, **headers):
    return client.post(f"{API}/auth/login", json={"email": f"{role}@example.com", "password": PASSWORD}, headers=headers)


def lines(db, **where):
    db.expire_all()
    return list(db.scalars(select(SystemLog).where(*[getattr(SystemLog, key) == value for key, value in where.items()]).order_by(SystemLog.id)))


def data(client, auth, **params):
    response = client.get(f"{API}/system-logs/data", params=params, headers=auth("super_admin"))  # the Audit permission: Super Admin and Developer have it
    assert response.status_code == 200, response.text
    return response.json()


def test_a_sign_in_is_a_line_with_the_address_and_screen_size(client, people, db):
    assert sign_in(client, "employee", **{"X-Screen-Resolution": "1920x1080"}).status_code == 200
    (line,) = lines(db, action="Login")
    assert (line.user_name, line.log_type, line.module, line.screen_resolution) == ("Employee", "LoginLogout", "Dashboard", "1920x1080")
    assert line.user_id == people["users"]["employee"].id and line.ip_address == "testclient" and line.created_at


def test_a_screen_size_that_is_not_a_size_is_dropped_and_forwarded_for_is_ignored_unless_trusted(client, people, db, monkeypatch):
    sign_in(client, "employee", **{"X-Screen-Resolution": "<script>", "X-Forwarded-For": "10.9.9.9"})
    assert (lines(db)[0].screen_resolution, lines(db)[0].ip_address) == ("", "testclient")
    monkeypatch.setattr(get_settings(), "trust_forwarded_for", True)
    sign_in(client, "employee", **{"X-Forwarded-For": "10.9.9.9, 10.0.0.1"})
    assert lines(db)[1].ip_address == "10.9.9.9"


def test_a_failed_sign_in_is_a_line_with_the_email_and_never_the_password(client, people, db):
    response = client.post(f"{API}/auth/login", json={"email": "Employee@Example.com", "password": "not-the-password"})
    assert response.status_code == 401
    (line,) = lines(db, action="Login Failed")
    assert line.user_id is None and line.user_name == "employee@example.com"
    assert "not-the-password" not in " ".join(f"{line.detail} {line.user_name}" for line in lines(db))


def test_logout_is_a_line_and_needs_a_signed_in_person(client, auth, db):
    assert client.post(f"{API}/auth/logout").status_code == 401
    assert client.post(f"{API}/auth/logout", headers=auth("employee")).status_code == 200
    assert [line.action for line in lines(db)] == ["Login", "Logout"]


def test_a_successful_change_is_a_line_and_a_refused_or_failed_one_is_not(client, auth, db):
    hr = auth("hr_admin")
    created = client.post(f"{API}/departments", json={"name": "Legal", "code": "L1"}, headers=hr)
    client.post(f"{API}/departments", json={"name": "legal"}, headers=hr)  # 409: already there
    client.post(f"{API}/departments", json={"name": "Sneaky"}, headers=auth("employee"))  # 403
    client.put(f"{API}/departments/{created.json()['id']}", json={"name": "Legal Affairs"}, headers=hr)
    client.delete(f"{API}/departments/{created.json()['id']}", headers=hr)
    made = [(line.action, line.log_type, line.module, line.detail) for line in lines(db, user_name="Hr Admin") if line.log_type != "LoginLogout"]
    assert made == [("Create", "Insert", "Organization", "POST /departments"), ("Update", "Update", "Organization", f"PUT /departments/{created.json()['id']}"),
                    ("Delete", "Delete", "Organization", f"DELETE /departments/{created.json()['id']}")]


def test_opening_a_record_or_a_report_is_a_view_but_loading_a_list_is_not(client, auth, people, db):
    hr = auth("hr_admin")
    client.get(f"{API}/employees", headers=hr)
    client.get(f"{API}/departments", headers=hr)
    client.get(f"{API}/notifications", headers=hr)
    employee_id = people["staff"].id
    for _ in range(3):  # the same record again within a minute is one line
        assert client.get(f"{API}/employees/{employee_id}", headers=hr).status_code == 200
    client.get(f"{API}/employees/{people['other'].id}", headers=hr)
    views = [(line.action, line.log_type, line.module, line.detail) for line in lines(db, action="View")]
    assert views == [("View", "View", "Employee", f"GET /employees/{employee_id}"), ("View", "View", "Employee", f"GET /employees/{people['other'].id}")]


def test_the_data_logs_come_newest_first_with_where_the_person_works(client, auth, people, db):
    dept = Department(name="Development Department")
    db.add(dept)
    db.flush()
    boss = people["users"]["hr_admin"]
    worker = Employee(code="21-10-1420", name="Hafeez", department_id=dept.id, country="Pakistan", city="Karachi", station="NTP INV", sub_department="AI Engineering", employee_group="Inoviotech")
    db.add(worker)
    db.flush()
    boss.employee_id = worker.id
    db.commit()
    sign_in(client, "hr_admin", **{"X-Screen-Resolution": "1536x864"})
    reader = auth("super_admin")  # the reader signs in first, so the last line is the change
    client.post(f"{API}/departments", json={"name": "Legal"}, headers=auth("hr_admin"))
    result = data(client, lambda role: reader if role == "super_admin" else auth(role))
    first = result["rows"][0]
    assert result["total"] == len(result["rows"]) >= 3 and first["action"] == "Create"  # the change made last
    login = next(row for row in result["rows"] if row["action"] == "Login" and row["screenResolution"])
    assert (login["userName"], login["logType"], login["module"], login["screenResolution"], login["code"]) == ("Hr Admin", "LoginLogout", "Dashboard", "1536x864", "21-10-1420")
    assert (login["departmentName"], login["subDeptName"], login["stationName"], login["cityName"], login["employeeGroup"]) == ("Development Department", "Development Department -> AI Engineering", "NTP INV", "Karachi", "Inoviotech")
    assert login["timeStamp"].count("-") == 2 and login["timeStamp"].endswith(("AM", "PM"))


def test_the_data_logs_can_be_narrowed(client, auth, people, db):
    sign_in(client, "employee")
    sign_in(client, "finance")
    client.post(f"{API}/departments", json={"name": "Legal"}, headers=auth("hr_admin"))
    assert {row["userName"] for row in data(client, auth, userName="Finance")["rows"]} == {"Finance"}
    assert {row["action"] for row in data(client, auth, logType="Insert")["rows"]} == {"Create"}
    assert {row["module"] for row in data(client, auth, module="Organization")["rows"]} == {"Organization"}
    assert {row["userName"] for row in data(client, auth, employeeName="employ")["rows"]} == {"Employee"}
    assert data(client, auth, iPAddress="10.")["rows"] == []
    assert data(client, auth, **{"from": "2999-01-01"})["rows"] == []
    assert data(client, auth, **{"from": "2000-01-01", "to": "2999-12-31"})["total"] >= 3
    assert client.get(f"{API}/system-logs/data", params={"from": "1/Oct/2026"}, headers=auth("super_admin")).status_code == 422


def test_user_last_login_is_each_logins_latest_sign_in_only(client, auth, people, db):
    sign_in(client, "employee")
    sign_in(client, "employee")
    sign_in(client, "finance")
    client.post(f"{API}/auth/login", json={"email": "developer@example.com", "password": "wrong"})  # never got in
    reader = auth("super_admin")
    rows = client.get(f"{API}/system-logs/last-logins", headers=reader).json()["rows"]
    assert sorted(row["userName"] for row in rows) == ["Employee", "Finance", "Super Admin"]
    employee_logins = lines(db, user_id=people["users"]["employee"].id, action="Login")
    mine = next(row for row in rows if row["userName"] == "Employee")
    assert mine["id"] == f"login-{employee_logins[-1].id}" and mine["code"] == "E-1"
    assert mine["lastLoginTime"].endswith(("AM", "PM")) and mine["lastLoginDate"].count("-") == 2
    assert [row["userName"] for row in client.get(f"{API}/system-logs/last-logins", params={"userName": "Finance"}, headers=reader).json()["rows"]] == ["Finance"]


def test_the_filters_offer_the_logins_and_where_they_work(client, auth, people):
    people["staff"].station, people["staff"].country = "NTP INV", "Pakistan"
    options = client.get(f"{API}/system-logs/options", headers=auth("super_admin")).json()
    assert {person["name"] for person in options["people"]} >= {"Employee", "Hr Admin"}
    assert options["lookups"]["stationName"] == ["NTP INV"] or options["lookups"]["stationName"] == []


def test_only_those_who_may_read_the_audit_see_the_logs(client, auth):
    for path in ("data", "last-logins", "options"):
        assert client.get(f"{API}/system-logs/{path}", headers=auth("employee")).status_code == 403
        assert client.get(f"{API}/system-logs/{path}").status_code == 401
        assert client.get(f"{API}/system-logs/{path}", headers=auth("developer")).status_code == 200


def test_looking_at_the_logs_is_not_logged_and_a_broken_log_never_breaks_the_request(client, auth, db, monkeypatch):
    hr, sa = auth("hr_admin"), auth("super_admin")
    before = len(lines(db))
    client.get(f"{API}/system-logs/data", headers=sa)
    client.get(f"{API}/audit-logs", headers=sa)
    assert len(lines(db)) == before

    def broken():
        raise RuntimeError("the table is not there")

    monkeypatch.setattr(system_log, "open_session", broken)
    assert client.post(f"{API}/departments", json={"name": "Still works"}, headers=hr).status_code == 201
    assert db.scalar(select(Department).where(Department.name == "Still works")) is not None
    assert User  # the models import stays used


def test_signing_in_and_out_still_work_before_the_system_logs_migration_is_applied(client, people, db):
    from sqlalchemy import text

    db.execute(text("DROP TABLE system_logs"))
    db.commit()
    assert client.post(f"{API}/auth/login", json={"email": "employee@example.com", "password": "wrong"}).status_code == 401
    token = sign_in(client, "employee")
    assert token.status_code == 200
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}
    assert client.post(f"{API}/auth/logout", headers=headers).status_code == 200
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 401  # Sign Out ends the token (security review A3)

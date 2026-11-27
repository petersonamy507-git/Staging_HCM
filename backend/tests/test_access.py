"""A Role Template that stands for more access gives the employee's login that access, but only when a super administrator assigns it."""

from sqlalchemy import select

from app.models import User
from app.services import access
from tests.conftest import PASSWORD

API = "/api/v1/employees"


def body(employee, **changes):
    return {"code": employee.code, "name": employee.name, "account_status": "Active", "profile": {}, **changes}


def login_role(db, email="employee@example.com"):
    db.expire_all()
    return db.scalar(select(User.role).where(User.email == email))


def test_the_templates_and_the_roles_they_stand_for():
    assert [access.role_for(t) for t in ("SystemAdmin", "System Administrator(Full Access)", "HREntityCordinator", "FirstlineHR", "AccountsHead", "User", "Manager", "", None)] == [
        "super_admin", "super_admin", "hr_admin", "hr_admin", "finance", "employee", "employee", "employee", "employee"]


def test_a_super_administrator_assigning_a_template_changes_the_login(client, auth, db, people):
    staff = people["staff"]
    assert login_role(db) == "employee"
    done = client.put(f"{API}/{staff.id}", json=body(staff, role_name="SystemAdmin"), headers=auth("super_admin"))
    assert done.status_code == 200
    assert login_role(db) == "super_admin"
    # and the login can now do what a super administrator does
    assert client.get("/api/v1/audit-logs", headers=auth("employee")).status_code == 200
    client.put(f"{API}/{staff.id}", json=body(staff, role_name="User"), headers=auth("super_admin"))
    assert login_role(db) == "employee"


def test_an_hr_login_cannot_hand_out_access_through_a_template(client, auth, db, people):
    staff = people["staff"]
    client.put(f"{API}/{staff.id}", json=body(staff, role_name="SystemAdmin"), headers=auth("hr_admin"))
    assert login_role(db) == "employee"  # the label changed, the access did not
    assert client.get("/api/v1/audit-logs", headers=auth("employee")).status_code == 403


def test_other_edits_leave_the_login_role_alone(client, auth, db, people):
    staff = people["staff"]
    db.scalar(select(User).where(User.email == "employee@example.com")).role = "hr_admin"
    db.commit()
    client.put(f"{API}/{staff.id}", json=body(staff, designation="Lead"), headers=auth("super_admin"))
    assert login_role(db) == "hr_admin"  # the template did not change, so nothing is synced


def test_a_new_employee_login_gets_the_templates_role_only_from_a_super_administrator(client, auth, db, people):
    made = client.post(API, json={"name": "New Admin", "username": "new.admin@example.com", "login_password": "Sunrise2026", "role_name": "SystemAdmin"}, headers=auth("super_admin"))
    assert made.status_code == 201 and login_role(db, "new.admin@example.com") == "super_admin"
    other = client.post(API, json={"name": "New HR Pick", "username": "new.pick@example.com", "login_password": "Sunrise2026", "role_name": "SystemAdmin"}, headers=auth("hr_admin"))
    assert other.status_code == 201 and login_role(db, "new.pick@example.com") == "employee"


def test_an_hr_manager_can_give_role_templates_to_new_employees_but_only_ones_they_hold_themselves(client, auth, db, people):
    from app.models import RoleTemplate

    people["staff"].role_name = "HR Manager(Limited Access)"  # the employee login becomes an HR manager
    db.add(RoleTemplate(name="User", permissions=sorted(access.default_permissions("User")), created_by="test", modified_by="test"))  # an edited template: it carries access
    db.add(RoleTemplate(name="Auditor", permissions=["read:audit"], created_by="test", modified_by="test"))  # more than an HR manager holds
    db.commit()
    manager = auth("employee")
    mine = client.get("/api/v1/auth/me", headers=manager).json()["permissions"]
    assert "write:access" in mine and "read:access" in mine and "write:employee" in mine
    made = client.post(API, json={"name": "New Person", "username": "new.person@example.com", "login_password": "Sunrise2026", "role_name": "User"}, headers=manager)
    assert made.status_code == 201 and login_role(db, "new.person@example.com") == "employee"
    assert client.get(f"{ACCESS}/templates", headers=manager).status_code == 200
    # ... but not a template that stands for more than the manager holds, and an ordinary HR login still cannot hand out an edited one
    over = client.post(API, json={"name": "Over Reach", "username": "over.reach@example.com", "login_password": "Sunrise2026", "role_name": "Auditor"}, headers=manager)
    assert over.status_code == 403 and "Only somebody who can manage roles" in over.json()["detail"]
    ordinary = client.post(API, json={"name": "Plain Hr", "username": "plain.hr@example.com", "login_password": "Sunrise2026", "role_name": "User"}, headers=auth("hr_admin"))
    assert ordinary.status_code == 403
    assert client.put(f"{ACCESS}/templates/User", json={"permissions": [*access.default_permissions("User"), "read:audit"]}, headers=manager).status_code == 403  # cannot give read:audit

ACCESS = "/api/v1/access"


def test_hr_can_look_at_permissions_but_only_a_manager_of_access_can_change_them(client, auth, people):
    catalog = client.get(f"{ACCESS}/catalog", headers=auth("hr_admin"))
    assert catalog.status_code == 200 and "read:employee" in catalog.json()["permissions"]
    listing = client.get(f"{ACCESS}/templates", headers=auth("hr_admin")).json()
    assert [row["name"] for row in listing][:3] == ["Manager", "User", "SystemAdmin"]
    assert next(row for row in listing if row["name"] == "SystemAdmin")["permissions"] == ["*"]
    assert client.get(f"{ACCESS}/templates", headers=auth("employee")).status_code == 403
    assert client.post(f"{ACCESS}/templates", json={"name": "Auditors"}, headers=auth("hr_admin")).status_code == 403
    assert client.put(f"{ACCESS}/templates/User", json={"permissions": []}, headers=auth("hr_admin")).status_code == 403


def test_a_new_template_and_its_permissions_reach_the_login(client, auth, db, people):
    admin, staff = auth("super_admin"), people["staff"]
    made = client.post(f"{ACCESS}/templates", json={"name": "Payroll Viewer", "clone_of": "User"}, headers=admin)
    assert made.status_code == 201 and made.json()["permissions"] == sorted(access.default_permissions("User"))
    assert client.post(f"{ACCESS}/templates", json={"name": "payroll viewer"}, headers=admin).status_code == 409
    saved = client.put(f"{ACCESS}/templates/Payroll Viewer", json={"permissions": [*made.json()["permissions"], "read:payroll", "approve:payroll", "nonsense"]}, headers=admin)
    assert saved.status_code == 200 and "approve:payroll" in saved.json()["permissions"] and "nonsense" not in saved.json()["permissions"]
    assert client.get("/api/v1/auth/me", headers=auth("employee")).json()["permissions"].count("approve:payroll") == 0
    client.put(f"{API}/{staff.id}", json=body(staff, role_name="Payroll Viewer"), headers=admin)
    assert login_role(db) == "finance"
    assert "approve:payroll" in client.get("/api/v1/auth/me", headers=auth("employee")).json()["permissions"]
    # HR cannot hand the edited template out, and the template cannot be deleted while somebody has it
    assert client.put(f"{API}/{people['other'].id}", json=body(people["other"], role_name="Payroll Viewer"), headers=auth("hr_admin")).status_code == 403
    assert client.delete(f"{ACCESS}/templates/Payroll Viewer", headers=admin).status_code == 409
    client.put(f"{API}/{staff.id}", json=body(staff, role_name="User"), headers=admin)
    assert login_role(db) == "employee"
    assert client.delete(f"{ACCESS}/templates/Payroll Viewer", headers=admin).status_code == 204


def test_one_employees_own_permissions_sit_on_top_of_the_template(client, auth, db, people):
    admin, staff = auth("super_admin"), people["staff"]
    assert client.get("/api/v1/audit-logs", headers=auth("employee")).status_code == 403
    view = client.put(f"{ACCESS}/employees/{staff.id}", json={"granted": ["read:audit", "read:employee"], "revoked": ["write:attendance", "read:payroll"]}, headers=admin).json()
    assert view["granted"] == ["read:audit"] and view["revoked"] == ["write:attendance"]  # only what differs from the template is kept
    assert client.get("/api/v1/audit-logs", headers=auth("employee")).status_code == 200
    perms = client.get("/api/v1/auth/me", headers=auth("employee")).json()["permissions"]
    assert "read:audit" in perms and "write:attendance" not in perms
    cleared = client.put(f"{ACCESS}/employees/{staff.id}", json={"granted": [], "revoked": []}, headers=admin).json()
    assert cleared["granted"] == [] and cleared["revoked"] == []
    assert client.get("/api/v1/audit-logs", headers=auth("employee")).status_code == 403


def test_managing_access_never_hands_out_more_than_you_have(client, auth, db, people):
    admin, staff = auth("super_admin"), people["staff"]
    client.post(f"{ACCESS}/templates", json={"name": "Access Clerk", "clone_of": "User"}, headers=admin)
    client.put(f"{ACCESS}/templates/Access Clerk", json={"permissions": [*sorted(access.default_permissions("User")), "write:access", "read:access"]}, headers=admin)
    client.put(f"{API}/{staff.id}", json=body(staff, role_name="Access Clerk"), headers=admin)
    clerk = auth("employee")
    assert client.get(f"{ACCESS}/templates", headers=clerk).status_code == 200
    assert client.post(f"{ACCESS}/templates", json={"name": "Everything", "clone_of": "SystemAdmin"}, headers=clerk).status_code == 403
    assert client.put(f"{ACCESS}/templates/Manager", json={"permissions": ["*"]}, headers=clerk).status_code == 403
    assert client.put(f"{ACCESS}/templates/Manager", json={"permissions": ["read:payroll"]}, headers=clerk).status_code == 403
    assert client.put(f"{ACCESS}/employees/{people['other'].id}", json={"granted": ["approve:payroll"], "revoked": []}, headers=clerk).status_code == 403
    # and the clerk cannot take the template away from themselves
    assert client.put(f"{ACCESS}/templates/Access Clerk", json={"permissions": sorted(access.default_permissions("User"))}, headers=clerk).status_code == 422
    assert client.put(f"{ACCESS}/employees/{staff.id}", json={"granted": [], "revoked": ["write:access"]}, headers=clerk).status_code == 422


def test_an_unapplied_template_is_reported_and_can_be_applied(client, auth, db, people):
    admin, staff = auth("super_admin"), people["staff"]
    staff.role_name = "HREntityCordinator"  # imported that way, the login never followed
    db.commit()
    view = client.get(f"{ACCESS}/employees/{staff.id}", headers=admin).json()
    assert view["in_sync"] is False and view["login_role"] == "employee" and "approve:request" in view["effective"]
    applied = client.post(f"{ACCESS}/employees/{staff.id}/apply", headers=admin).json()
    assert applied["in_sync"] is True and applied["login_role"] == "hr_admin"


def test_a_user_role_employee_without_a_password_gets_the_default_login(client, auth, db):
    made = client.post(API, json={"name": "Default Pass", "username": "default.pass@example.com", "role_name": "User"}, headers=auth("hr_admin"))
    assert made.status_code == 201
    signed_in = client.post("/api/v1/auth/login", json={"email": "default.pass@example.com", "password": "123"})
    assert signed_in.status_code == 200 and "access_token" in signed_in.json()
    # other roles get no default login, and a password somebody types still has to be strong
    other = client.post(API, json={"name": "No Default", "username": "no.default@example.com", "role_name": "Manager"}, headers=auth("hr_admin"))
    assert other.status_code == 201 and db.scalar(select(User).where(User.email == "no.default@example.com")) is None
    weak = client.post(API, json={"name": "Weak One", "username": "weak.one@example.com", "role_name": "User", "login_password": "123"}, headers=auth("hr_admin"))
    assert weak.status_code == 422


def test_edit_employee_moves_the_login_with_the_user_name_and_sets_a_typed_password(client, auth, db, people):
    admin = auth("super_admin")
    staff = people["staff"].id
    body = {"code": "E-1", "name": "Test Employee", "username": "employee@example.com"}
    login = lambda email, password=PASSWORD: client.post("/api/v1/auth/login", json={"email": email, "password": password}).status_code
    put = lambda **extra: client.put(f"/api/v1/employees/{staff}", json={**body, **extra}, headers=admin)

    assert put().status_code == 200 and login("employee@example.com") == 200  # saving without a change never touches the login
    assert put(username="renamed@example.com").status_code == 200
    assert login("renamed@example.com") == 200 and login("employee@example.com") == 401  # the login follows the User Name

    assert put(username="renamed@example.com", login_password="Brand-new1").status_code == 200
    assert login("renamed@example.com", "Brand-new1") == 200 and login("renamed@example.com") == 401  # the typed password replaced the old one
    assert put(username="renamed@example.com", login_password="short").status_code == 422  # same strength rule as everywhere

    assert put(username="hr_admin@example.com").status_code == 409  # another login already has that address
    assert login("renamed@example.com", "Brand-new1") == 200


def test_hr_without_login_rights_moves_an_ordinary_login_with_the_user_name_but_cannot_set_passwords(client, auth, db, people):
    staff = people["staff"].id
    body = {"code": "E-1", "name": "Test Employee", "username": "employee@example.com"}
    hr = auth("hr_admin")  # HR edits employees but does not manage logins
    put = lambda **extra: client.put(f"/api/v1/employees/{staff}", json={**body, **extra}, headers=hr)
    login = lambda email: client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).status_code
    assert put().status_code == 200
    assert put(username="moved@example.com").status_code == 200 and login("moved@example.com") == 200 and login("employee@example.com") == 401
    assert put(username="moved@example.com", login_password="Brand-new1").status_code == 403  # a password is login management
    assert put(username="finance@example.com").status_code == 409  # taken by another login
    # the login of a person with more access is not moved by somebody with less
    other = people["other"]
    other.username = "other@example.com"
    db.add(User(email="other@example.com", full_name="Other", password_hash=people["users"]["employee"].password_hash, role="super_admin", employee_id=other.id))
    db.commit()
    moved = client.put(f"/api/v1/employees/{other.id}", json={"code": "E-2", "name": "Other Employee", "username": "elsewhere@example.com"}, headers=hr)
    assert moved.status_code == 403


def test_any_save_of_an_employee_carries_the_name_and_user_name_to_the_login(db, people):
    """The same rule for uploads and requests: it runs when the employee is saved, whoever saves it."""
    staff = people["staff"]
    staff.username = "first@example.com"
    db.commit()
    login = db.scalar(select(User).where(User.employee_id == staff.id))
    assert login.email == "first@example.com"  # an ordinary login follows the User Name
    staff.name, staff.username = "Renamed Person", "second@example.com"
    db.commit()
    db.refresh(login)
    assert (login.email, login.full_name) == ("second@example.com", "Renamed Person")
    staff.username = "finance@example.com"  # another login already has this address: the login keeps its own
    db.commit()
    db.refresh(login)
    assert login.email == "second@example.com"
    boss = User(email="boss@example.com", full_name="Boss", password_hash=login.password_hash, role="hr_admin", employee_id=people["other"].id)
    db.add(boss)
    db.commit()
    people["other"].username = "elsewhere@example.com"  # a login with more access is moved only by the guarded paths
    db.commit()
    db.refresh(boss)
    assert boss.email == "boss@example.com"


def test_the_user_role_cannot_edit_a_profile_or_reach_a_login_through_edit_employee(client, auth, db, people):
    """An ordinary employee changes their details by filing an Employee Profile / Info Request that HR approves; Edit Employee, with its User Name and password, is not theirs."""
    mine = people["staff"].id  # the `employee` login belongs to this person
    me = auth("employee")
    body = {"code": "E-1", "name": "Test Employee", "username": "mine@example.com", "login_password": "Brand-new1", "designation": "Boss"}
    assert client.put(f"/api/v1/employees/{mine}", json=body, headers=me).status_code == 403
    assert client.patch(f"/api/v1/employees/{mine}/flags", json={"account_status": "Inactive"}, headers=me).status_code == 403
    assert client.post("/api/v1/employees", json={**body, "code": "E-9"}, headers=me).status_code == 403
    # nothing was written, and the old address and password still work
    assert client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 200
    assert client.post("/api/v1/auth/login", json={"email": "mine@example.com", "password": "Brand-new1"}).status_code == 401
    assert "write:employee" not in access.permissions_of(db, people["users"]["employee"])

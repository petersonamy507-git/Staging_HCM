from tests.conftest import PASSWORD


def test_health_checks_database(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_login_success_and_me(client, auth):
    me = client.get("/api/v1/auth/me", headers=auth("hr_admin"))
    assert me.status_code == 200
    assert me.json()["role"] == "hr_admin"
    assert "password" not in str(me.json()).lower()


def test_login_rejects_wrong_password_and_unknown_email(client, people):
    wrong = client.post("/api/v1/auth/login", json={"email": "hr_admin@example.com", "password": "nope"})
    unknown = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_protected_route_requires_token(client):
    assert client.get("/api/v1/employees").status_code == 401
    assert client.get("/api/v1/employees", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_inactive_user_cannot_log_in(client, people, db):
    people["users"]["employee"].is_active = False
    db.commit()
    response = client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD})
    assert response.status_code == 401


def test_change_password_flow(client, auth):
    headers = auth("employee")
    bad = client.post("/api/v1/auth/change-password", headers=headers, json={"current_password": "x", "new_password": "Another1!pw"})
    assert bad.status_code == 400
    same = client.post("/api/v1/auth/change-password", headers=headers, json={"current_password": PASSWORD, "new_password": PASSWORD})
    assert same.status_code == 400
    ok = client.post("/api/v1/auth/change-password", headers=headers, json={"current_password": PASSWORD, "new_password": "Another1!pw"})
    assert ok.status_code == 200
    again = client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": "Another1!pw"})
    assert again.status_code == 200


def test_only_super_admin_manages_users(client, auth):
    body = {"email": "new@example.com", "full_name": "New Dev", "password": "Devpass123", "role": "developer"}
    assert client.post("/api/v1/users", json=body, headers=auth("hr_admin")).status_code == 403
    assert client.post("/api/v1/users", json=body, headers=auth("developer")).status_code == 403
    created = client.post("/api/v1/users", json=body, headers=auth("super_admin"))
    assert created.status_code == 201
    assert created.json()["role"] == "developer"
    dup = client.post("/api/v1/users", json=body, headers=auth("super_admin"))
    assert dup.status_code == 409
    bad_role = client.post("/api/v1/users", json={**body, "email": "x@example.com", "role": "root"}, headers=auth("super_admin"))
    assert bad_role.status_code == 422


def test_super_admin_resets_password(client, auth, people):
    target = people["users"]["employee"].id
    body = {"new_password": "Brandnew123"}
    assert client.post(f"/api/v1/users/{target}/reset-password", json=body, headers=auth("hr_admin")).status_code == 403
    assert client.post("/api/v1/users/9999/reset-password", json=body, headers=auth("super_admin")).status_code == 404
    assert client.post(f"/api/v1/users/{target}/reset-password", json={"new_password": "short"}, headers=auth("super_admin")).status_code == 422
    assert client.post(f"/api/v1/users/{target}/reset-password", json=body, headers=auth("super_admin")).status_code == 200
    assert client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": "Brandnew123"}).status_code == 200
    logs = client.get("/api/v1/audit-logs", headers=auth("super_admin")).json()
    assert "Brandnew123" not in str(logs)


def test_developer_can_read_audit_but_not_write_data(client, auth):
    dev = auth("developer")
    assert client.get("/api/v1/audit-logs", headers=dev).status_code == 200
    assert client.post("/api/v1/departments", json={"name": "Ops"}, headers=dev).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=auth("employee")).status_code == 403


def test_five_wrong_passwords_lock_the_address_for_a_while(client, people):
    wrong = lambda: client.post("/api/v1/auth/login", json={"email": "hr_admin@example.com", "password": "Wrong-pass-1"})
    assert [wrong().status_code for _ in range(5)] == [401] * 5
    locked = wrong()
    assert locked.status_code == 429 and "Retry-After" in locked.headers
    # even the right password waits out the lock-out, and other addresses are unaffected
    assert client.post("/api/v1/auth/login", json={"email": "hr_admin@example.com", "password": PASSWORD}).status_code == 429
    assert client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 200


def test_a_good_sign_in_clears_the_failure_count(client, people):
    for _ in range(4):
        client.post("/api/v1/auth/login", json={"email": "developer@example.com", "password": "nope-nope-1"})
    assert client.post("/api/v1/auth/login", json={"email": "developer@example.com", "password": PASSWORD}).status_code == 200
    for _ in range(4):
        assert client.post("/api/v1/auth/login", json={"email": "developer@example.com", "password": "nope-nope-1"}).status_code == 401


def test_new_passwords_must_be_reasonable(client, auth, people):
    headers = auth("employee")
    change = lambda new: client.post("/api/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": new}, headers=headers).status_code
    assert change("short1") == 422 and change("onlyletters") == 422 and change("12345678") == 422 and change("password123") == 422 and change("aaaaaaa1") == 422
    assert change("Better-Pass-42") == 200


def test_remember_me_gives_a_long_lived_token(client, people):
    import jwt

    from app.core.config import get_settings

    def lifetime(**extra):
        token = client.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD, **extra}).json()["access_token"]
        claims = jwt.decode(token, get_settings().jwt_secret, algorithms=[get_settings().jwt_algorithm])
        return claims["exp"] - claims["iat"]

    assert lifetime() == 60 * 60
    assert lifetime(remember=True) == 30 * 24 * 3600


def test_a_signed_in_person_can_refresh_their_token(client, auth):
    headers = auth("employee")
    fresh = client.post("/api/v1/auth/refresh", json={"remember": False}, headers=headers)
    assert fresh.status_code == 200 and fresh.json()["access_token"]
    again = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {fresh.json()['access_token']}"})
    assert again.status_code == 200 and again.json()["email"] == "employee@example.com"
    assert client.post("/api/v1/auth/refresh", json={"remember": True}).status_code == 401

"""Two-factor sign-in with an authenticator app: the code maths, the QR set-up, the second sign-in step, recovery codes and the roles that must use it."""

import time

import pytest

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.models import User
from app.services import two_factor
from tests.conftest import PASSWORD

API = "/api/v1"


@pytest.fixture(autouse=True)
def fresh_failures(monkeypatch):
    monkeypatch.setattr(get_settings(), "two_factor_enforce", True)  # the other tests run with the requirement off
    monkeypatch.setattr(get_settings(), "two_factor_scope", "admins")  # most tests here are about the admin roles being forced and the others being free to choose
    auth_endpoints._failures.clear()
    yield
    auth_endpoints._failures.clear()


def sign_in(client, role):
    return client.post(f"{API}/auth/login", json={"email": f"{role}@example.com", "password": PASSWORD}).json()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def code_for(db, role, ahead=0):
    """The code the person's app would show now (or `ahead` 30-second steps later; each code works once, so tests move forward)."""
    user = db.query(User).filter_by(email=f"{role}@example.com").one()
    db.refresh(user)
    return two_factor._code(two_factor.unseal(user.totp_secret), int(time.time() // 30) + ahead)


def turn_on(client, db, role, ahead=0):
    token = sign_in(client, role)["access_token"]
    setup = client.post(f"{API}/auth/2fa/setup", json={}, headers=bearer(token))
    assert setup.status_code == 200, setup.text
    done = client.post(f"{API}/auth/2fa/enable", json={"code": code_for(db, role, ahead)}, headers=bearer(token))
    assert done.status_code == 200, done.text
    return done.json()["recovery_codes"]


def test_the_code_follows_rfc_6238():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890", the RFC's test key
    assert two_factor._code(secret, 59 // 30) == "287082"  # the RFC value 94287082, last six digits
    assert two_factor.check(secret, "287082", now=59) == 1
    assert two_factor.check(secret, "287082", last_step=1, now=59) is None  # a code is good once
    assert two_factor.check(secret, "000000", now=59) is None
    assert two_factor.check(secret, "28 70 82 ", now=59) == 1  # spaces from the phone are ignored


def test_setup_gives_a_qr_code_and_nothing_is_on_until_a_code_is_confirmed(client, auth, db, people):
    headers = auth("employee")
    body = client.post(f"{API}/auth/2fa/setup", json={}, headers=headers).json()
    assert body["qr_svg"].startswith("<svg") and body["otpauth_uri"].startswith("otpauth://totp/InovioHCM")
    assert body["secret"] in body["otpauth_uri"]
    assert sign_in(client, "employee")["access_token"]  # still a plain sign-in: the secret is not active yet
    me = client.get(f"{API}/auth/me", headers=headers).json()
    assert me["two_factor"] is False and me["two_factor_required"] is False


def test_asking_for_the_qr_code_again_shows_the_same_secret_so_the_first_scan_still_works(client, auth, db, people):
    token = sign_in(client, "hr_admin")["mfa_token"]
    first = client.post(f"{API}/auth/2fa/setup", json={"mfa_token": token}).json()
    second = client.post(f"{API}/auth/2fa/setup", json={"mfa_token": token}).json()  # a reload, a second tab or React's double effect
    assert first["secret"] == second["secret"] and first["otpauth_uri"] == second["otpauth_uri"]
    user = db.query(User).filter_by(email="hr_admin@example.com").one()
    db.refresh(user)
    done = client.post(f"{API}/auth/2fa/enable", json={"mfa_token": token, "code": two_factor._code(first["secret"], int(time.time() // 30))})
    assert done.status_code == 200, done.text


def test_a_wrong_code_does_not_turn_it_on(client, auth, db, people):
    headers = auth("employee")
    client.post(f"{API}/auth/2fa/setup", json={}, headers=headers)
    assert client.post(f"{API}/auth/2fa/enable", json={"code": "000000"}, headers=headers).status_code == 401
    assert db.query(User).filter_by(email="employee@example.com").one().totp_enabled is False


def test_a_login_with_two_factor_needs_the_code_after_the_password(client, auth, db, people):
    recovery = turn_on(client, db, "employee")
    assert len(recovery) == 10
    first = sign_in(client, "employee")
    assert first["mfa_required"] is True and first["access_token"] == "" and first["mfa_token"]
    # the short token is not a login token
    assert client.get(f"{API}/auth/me", headers=bearer(first["mfa_token"])).status_code == 401
    # wrong code
    assert client.post(f"{API}/auth/2fa/verify", json={"mfa_token": first["mfa_token"], "code": "123456"}).status_code == 401
    good = code_for(db, "employee", ahead=1)
    opened = client.post(f"{API}/auth/2fa/verify", json={"mfa_token": first["mfa_token"], "code": good})
    assert opened.status_code == 200 and opened.json()["access_token"]
    assert client.get(f"{API}/auth/me", headers=bearer(opened.json()["access_token"])).json()["two_factor"] is True
    # the same code cannot be used twice
    again = client.post(f"{API}/auth/2fa/verify", json={"mfa_token": sign_in(client, "employee")["mfa_token"], "code": good})
    assert again.status_code == 401


def test_a_recovery_code_works_once(client, auth, db, people):
    recovery = turn_on(client, db, "employee")
    token = sign_in(client, "employee")["mfa_token"]
    assert client.post(f"{API}/auth/2fa/verify", json={"mfa_token": token, "code": recovery[0].lower()}).status_code == 200
    token = sign_in(client, "employee")["mfa_token"]
    assert client.post(f"{API}/auth/2fa/verify", json={"mfa_token": token, "code": recovery[0]}).status_code == 401
    assert client.post(f"{API}/auth/2fa/verify", json={"mfa_token": token, "code": recovery[1]}).status_code == 200
    user = db.query(User).filter_by(email="employee@example.com").one()
    db.refresh(user)
    assert len(user.totp_recovery) == 8 and recovery[0] not in str(user.totp_recovery)  # hashes only, and two are spent


def test_too_many_wrong_codes_lock_the_second_step(client, auth, db, people):
    turn_on(client, db, "employee")
    token = sign_in(client, "employee")["mfa_token"]
    for _ in range(5):
        assert client.post(f"{API}/auth/2fa/verify", json={"mfa_token": token, "code": "111111"}).status_code == 401
    assert client.post(f"{API}/auth/2fa/verify", json={"mfa_token": token, "code": code_for(db, "employee", ahead=1)}).status_code == 429


def test_an_hr_login_must_set_it_up_before_it_gets_in(client, db, people):
    first = sign_in(client, "hr_admin")
    assert first["mfa_setup_required"] is True and first["access_token"] == ""
    token = first["mfa_token"]
    setup = client.post(f"{API}/auth/2fa/setup", json={"mfa_token": token})
    assert setup.status_code == 200 and setup.json()["qr_svg"].startswith("<svg")
    assert client.post(f"{API}/auth/2fa/enable", json={"mfa_token": token, "code": "000000"}).status_code == 401
    done = client.post(f"{API}/auth/2fa/enable", json={"mfa_token": token, "code": code_for(db, "hr_admin")})
    assert done.status_code == 200 and len(done.json()["recovery_codes"]) == 10
    me = client.get(f"{API}/auth/me", headers=bearer(done.json()["access_token"])).json()
    assert me["two_factor"] is True and me["two_factor_required"] is True
    assert sign_in(client, "hr_admin")["mfa_required"] is True  # from now on the code is asked for


def test_with_scope_all_every_role_except_the_user_role_must_use_it(client, db, people, monkeypatch):
    monkeypatch.setattr(get_settings(), "two_factor_scope", "all")
    for role in ("super_admin", "hr_admin", "finance", "developer"):
        assert two_factor.required_for(people["users"][role]) is True
    assert two_factor.required_for(people["users"]["employee"]) is False  # the User role signs in with the password alone unless the person turns it on
    assert sign_in(client, "employee")["access_token"]
    first = sign_in(client, "developer")
    assert first["mfa_setup_required"] is True and first["access_token"] == ""
    token = first["mfa_token"]
    client.post(f"{API}/auth/2fa/setup", json={"mfa_token": token})
    done = client.post(f"{API}/auth/2fa/enable", json={"mfa_token": token, "code": code_for(db, "developer")})
    assert done.status_code == 200 and client.get(f"{API}/auth/me", headers=bearer(done.json()["access_token"])).json()["two_factor_required"] is True
    # the hidden developer login is never forced
    from app.core.permissions import SYSTEM_DEVELOPER
    hidden = User(email="hidden@example.com", full_name="Hidden", password_hash=people["users"]["employee"].password_hash, role=SYSTEM_DEVELOPER)
    assert two_factor.required_for(hidden) is False


def test_the_roles_that_must_use_it(db, people):
    for role in ("super_admin", "hr_admin", "finance"):
        assert two_factor.required_for(people["users"][role]) is True
    for role in ("employee", "developer"):
        assert two_factor.required_for(people["users"][role]) is False


def test_an_optional_login_can_turn_it_off_a_required_one_cannot(client, auth, db, people):
    recovery = turn_on(client, db, "employee")
    token = sign_in(client, "employee")["mfa_token"]
    opened = client.post(f"{API}/auth/2fa/verify", json={"mfa_token": token, "code": code_for(db, "employee", ahead=1)}).json()["access_token"]
    body = {"password": "wrong-password-1", "code": recovery[0]}  # a code of the app works once per 30 seconds, so a recovery code is used here
    assert client.post(f"{API}/auth/2fa/disable", json=body, headers=bearer(opened)).status_code == 400
    body["password"] = PASSWORD
    assert client.post(f"{API}/auth/2fa/disable", json=body, headers=bearer(opened)).status_code == 200
    assert "access_token" in sign_in(client, "employee") and sign_in(client, "employee")["access_token"]

    token = sign_in(client, "hr_admin")["mfa_token"]
    client.post(f"{API}/auth/2fa/setup", json={"mfa_token": token})
    done = client.post(f"{API}/auth/2fa/enable", json={"mfa_token": token, "code": code_for(db, "hr_admin")}).json()
    forbidden = client.post(f"{API}/auth/2fa/disable", json={"password": PASSWORD, "code": code_for(db, "hr_admin", ahead=1)}, headers=bearer(done["access_token"]))
    assert forbidden.status_code == 403


def test_an_administrator_can_reset_a_lost_phone(client, auth, db, people, monkeypatch):
    turn_on(client, db, "employee")
    employee = people["users"]["employee"]
    assert client.post(f"{API}/users/{employee.id}/two-factor/reset", headers=auth("developer")).status_code == 403
    monkeypatch.setattr(get_settings(), "two_factor_enforce", False)  # so the administrator can sign in here without setting it up
    done = client.post(f"{API}/users/{employee.id}/two-factor/reset", headers=auth("super_admin"))
    assert done.status_code == 200
    assert sign_in(client, "employee")["access_token"]  # an optional login is back to a plain sign-in


def test_the_secret_is_stored_encrypted(client, auth, db, people):
    client.post(f"{API}/auth/2fa/setup", json={}, headers=auth("employee"))
    user = db.query(User).filter_by(email="employee@example.com").one()
    db.refresh(user)
    secret = two_factor.unseal(user.totp_secret)
    assert secret and secret not in user.totp_secret

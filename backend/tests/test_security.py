"""Security regression tests from the penetration test of 28 Oct 2026 (synthetic data, in-memory database only).

Each test states the secure behaviour. A failure here means a login can do something it must not: reach another login's data, give itself more
access, forge a session, or read ID and bank numbers that its permissions do not cover.
"""

import json
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, password_fingerprint
from app.main import app
from app.models import Employee, EmployeeSalary, Notification, Payslip, RoleTemplate, User

API = "/api/v1"
PASSWORD = "Passw0rd!x"
STRONG = "Str0ngPass99"
TEMPLATE = "Complete but no Organization Edit rights"


def make_login(client, db, email, permissions, code=None, group=""):
    """An employee with a login whose Role Template holds exactly `permissions`; returns (employee, auth headers)."""
    employee = Employee(code=code or email.split("@")[0].upper(), name=email.split("@")[0].title(), role_name=f"Template {email}", employee_group=group)
    db.add(employee)
    db.flush()
    db.add(RoleTemplate(name=employee.role_name, permissions=list(permissions), created_by="test", modified_by="test"))
    db.add(User(email=email, full_name=employee.name, password_hash=hash_password(PASSWORD), role="employee", employee_id=employee.id))
    db.commit()
    response = client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return employee, {"Authorization": f"Bearer {response.json()['access_token']}"}


# ---- privilege escalation ---------------------------------------------------------------------------------------------


def test_hr_cannot_give_themselves_a_built_in_template_that_carries_more_access(client, auth, db, people):
    hr = people["users"]["hr_admin"]
    me = Employee(code="H-1", name="Hr Person")
    db.add(me)
    db.flush()
    hr.employee_id = me.id
    db.commit()
    headers = auth("hr_admin")
    assert "read:audit" not in client.get(f"{API}/auth/me", headers=headers).json()["permissions"]
    done = client.put(f"{API}/employees/{me.id}", json={"code": "H-1", "name": "Hr Person", "role_name": TEMPLATE}, headers=headers)
    assert done.status_code == 403
    assert "read:audit" not in client.get(f"{API}/auth/me", headers=headers).json()["permissions"]


def test_a_delegated_user_manager_cannot_create_or_take_over_a_more_powerful_login(client, auth, db, people):
    _, headers = make_login(client, db, "usermanager@example.com", ["read:user", "write:user"])
    admin = people["users"]["super_admin"]
    made = client.post(f"{API}/users", json={"email": "evil@example.com", "full_name": "Evil Admin", "password": STRONG, "role": "super_admin"}, headers=headers)
    assert made.status_code == 403
    assert client.post(f"{API}/users/{admin.id}/reset-password", json={"new_password": STRONG}, headers=headers).status_code == 403
    assert client.patch(f"{API}/users/{admin.id}", json={"is_active": False}, headers=headers).status_code == 403
    mine = db.scalar(select(User).where(User.email == "usermanager@example.com"))
    assert client.patch(f"{API}/users/{mine.id}", json={"role": "super_admin"}, headers=headers).status_code == 403
    assert db.scalar(select(User).where(User.email == "evil@example.com")) is None
    # ... while the same person can still look after an ordinary login
    plain = people["users"]["employee"]
    assert client.post(f"{API}/users/{plain.id}/reset-password", json={"new_password": STRONG}, headers=headers).status_code == 200


def test_an_employee_cannot_file_a_pay_changing_request_for_themselves(client, auth, db, people):
    staff = people["staff"]
    db.add(EmployeeSalary(employee_id=staff.id, payroll_setup="Setup", monthly_gross=50000, details={}))
    db.commit()
    for screen in ("salary-changes", "bonus", "commission", "tax-adjustment", "hold-salary", "profit-fund", "attendance-close"):
        response = client.post(f"{API}/requests/{screen}", json={"data": {"employeeId": staff.id, "values": {"Amount": "900000", "AmountType": "Incremented", "Date": "2026-01-01"}}}, headers=auth("employee"))
        assert response.status_code == 403, screen
    # HR still files them
    ok = client.post(f"{API}/requests/bonus", json={"data": {"employeeId": staff.id, "values": {"Amount": "1000", "Title": "Eid", "Date": "2026-01-01"}}}, headers=auth("hr_admin"))
    assert ok.status_code in (201, 422), ok.text  # 422 only if the payroll rules reject this synthetic body; never 403


def test_the_role_claim_inside_a_token_is_not_trusted(client, db, people):
    employee = people["users"]["employee"]
    token = create_access_token(str(employee.id), {"role": "super_admin", "pv": password_fingerprint(employee.password_hash)})
    assert client.get(f"{API}/users", headers={"Authorization": f"Bearer {token}"}).status_code == 403


# ---- sessions --------------------------------------------------------------------------------------------------------


def forged(payload, key, algorithm):
    return jwt.encode(payload, key, algorithm=algorithm)


def test_forged_and_expired_tokens_are_refused(client, people):
    settings = get_settings()
    now = datetime.now(timezone.utc)
    sub = str(people["users"]["super_admin"].id)
    good = {"sub": sub, "iat": now, "exp": now + timedelta(minutes=5), "pv": password_fingerprint(people["users"]["super_admin"].password_hash)}
    for token in (
        jwt.encode(good, None, algorithm="none"),
        forged(good, "another-secret-another-secret-another-secret", "HS256"),
        forged({**good, "exp": now - timedelta(minutes=1)}, settings.jwt_secret, "HS256"),
        forged({k: v for k, v in good.items() if k != "sub"}, settings.jwt_secret, "HS256"),
        "not-a-token",
    ):
        response = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, token[:20]
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {forged(good, settings.jwt_secret, 'HS256')}"}).status_code == 200


def test_a_password_change_or_reset_ends_the_sessions_opened_before_it(client, auth, people):
    old = auth("employee")
    assert client.get(f"{API}/auth/me", headers=old).status_code == 200
    reset = client.post(f"{API}/users/{people['users']['employee'].id}/reset-password", json={"new_password": STRONG}, headers=auth("super_admin"))
    assert reset.status_code == 200
    assert client.get(f"{API}/auth/me", headers=old).status_code == 401
    fresh = client.post(f"{API}/auth/login", json={"email": "employee@example.com", "password": STRONG})
    assert fresh.status_code == 200
    token = {"Authorization": f"Bearer {fresh.json()['access_token']}"}
    assert client.get(f"{API}/auth/me", headers=token).status_code == 200
    changed = client.post(f"{API}/auth/change-password", json={"current_password": STRONG, "new_password": "An0therPass77"}, headers=token)
    assert changed.status_code == 200
    assert client.get(f"{API}/auth/me", headers=token).status_code == 401


def test_sign_in_is_throttled_per_address_and_does_not_reveal_which_part_was_wrong(client, people):
    wrong = {"email": "employee@example.com", "password": "nope-nope-1"}
    unknown = {"email": "nobody@example.com", "password": "nope-nope-1"}
    assert client.post(f"{API}/auth/login", json=wrong).json() == client.post(f"{API}/auth/login", json=unknown).json()
    for _ in range(8):
        client.post(f"{API}/auth/login", json={"email": "many@example.com", "password": "x"})
    assert client.post(f"{API}/auth/login", json={"email": "many@example.com", "password": "x"}).status_code == 429


def test_one_address_cannot_try_unlimited_accounts(client, people):
    """Throttling by e-mail alone lets one machine spray a password over every account; the address is limited too."""
    codes = [client.post(f"{API}/auth/login", json={"email": f"user{n}@example.com", "password": "Passw0rd!x"}).status_code for n in range(60)]
    assert 429 in codes


# ---- object-level access (IDOR) -------------------------------------------------------------------------------------


def test_one_employee_cannot_read_or_change_another_ones_things(client, auth, db, people):
    staff, other = people["staff"], people["other"]
    other_user = User(email="other@example.com", full_name="Other Employee", password_hash=hash_password(PASSWORD), role="employee", employee_id=other.id)
    db.add(other_user)
    db.flush()
    db.add(Payslip(employee_id=other.id, year=2026, month=9, payslip_type="Salary", gross=1, net=1, status="Approved"))
    db.add(Notification(user_id=other_user.id, title="private", body="private", kind="x"))
    db.commit()
    slip = db.scalar(select(Payslip.id))
    note = db.scalar(select(Notification.id))
    mine = auth("employee")
    assert client.get(f"{API}/payroll/payslips/{slip}", headers=mine).status_code == 404
    assert client.get(f"{API}/payroll/my-payslips", headers=mine).json() == []
    assert client.post(f"{API}/notifications/{note}/read", headers=mine).status_code == 404
    assert client.delete(f"{API}/notifications/{note}", headers=mine).status_code == 404
    assert client.get(f"{API}/attendance/shift-of", params={"employee_id": other.id, "day": "2026-09-01"}, headers=mine).status_code == 403
    assert client.get(f"{API}/leave-requests", params={"employee_id": other.id}, headers=mine).json()["total"] == 0
    asked = client.post(f"{API}/requests/employee-transfer", json={"data": {"employeeId": other.id}}, headers=mine)
    assert asked.status_code == 403  # nobody files for somebody else
    theirs = client.post(f"{API}/requests/employee-transfer", json={"data": {"employee": "Other Employee"}}, headers={"Authorization": f"Bearer {client.post(f'{API}/auth/login', json={'email': 'other@example.com', 'password': PASSWORD}).json()['access_token']}"})
    assert theirs.status_code == 201
    row = theirs.json()["id"]
    assert client.get(f"{API}/requests/employee-transfer", headers=mine).json()["total"] == 0
    assert client.patch(f"{API}/requests/employee-transfer/{row}/decision", json={"decision": "Cancelled"}, headers=mine).status_code == 404
    assert client.delete(f"{API}/requests/employee-transfer/{row}", headers=mine).status_code == 403
    assert client.patch(f"{API}/requests/employee-transfer/{row}/flag", json={"flag": True}, headers=mine).status_code == 404


def test_ordinary_employees_do_not_get_record_lists_that_belong_to_hr(client, auth):
    mine = auth("employee")
    for path in ("/records/org-biometric-device", "/records/payroll-fund", "/records/req:leave-request", "/settings/company", "/audit-logs", "/users", "/access/templates",
                 "/attendance/device-key", "/payroll/payslips", "/system-logs"):
        assert client.get(f"{API}{path}", headers=mine).status_code in (403, 404), path
    assert client.get(f"{API}/employees/export", headers=mine).status_code == 403


def test_the_employee_directory_hides_id_numbers_from_ordinary_logins(client, auth, db, people):
    people["other"].cnic, people["other"].emirates_id = "42101-1234567-1", "784-1990-1234567-1"
    people["other"].profile = {"AccountNo": "PK00ACCT123"}
    db.commit()
    body = client.get(f"{API}/employees", headers=auth("employee")).text
    assert "42101-1234567-1" not in body and "784-1990" not in body and "PK00ACCT123" not in body
    single = client.get(f"{API}/employees/{people['other'].id}", headers=auth("employee"))
    assert "42101-1234567-1" not in single.text and "PK00ACCT123" not in single.text


# ---- sensitive data in reports ------------------------------------------------------------------------------------------


def test_no_report_prints_id_or_bank_numbers_for_a_login_without_read_sensitive(client, db, people):
    from app.services import reports as engine

    cnic, account, gross = "42101-9988776-5", "PK36ACCT0099887766", "987654"
    target = people["other"]
    target.cnic, target.emirates_id, target.profile = cnic, "784-1999-7654321-0", {"AccountNo": account, "_salary": {"monthly": gross, "payroll": "S"}}
    db.add(EmployeeSalary(employee_id=target.id, payroll_setup="S", monthly_gross=987654, details={"accountNo": account}))
    db.commit()
    _, headers = make_login(client, db, "supervisor@example.com", ["read:employee", "read:attendance", "approve:attendance"])
    leaks = []
    for report_id in sorted(engine.REGISTRY):
        response = client.get(f"{API}/reports/{report_id}", headers=headers)
        if response.status_code != 200:
            continue
        text = json.dumps(response.json())
        if report_id in engine.PAYROLL_IDS:
            leaks.append((report_id, "payroll report opened without read:payroll"))
        for marker in (cnic, account, "784-1999-7654321-0", gross):
            if marker in text:
                leaks.append((report_id, marker))
    assert not leaks, leaks


# ---- injection ----------------------------------------------------------------------------------------------------------

PAYLOADS = ["' OR '1'='1", "1; DROP TABLE employees;--", "%", "_", "\\", '"><script>alert(1)</script>', "../../etc/passwd", "\x00", "9" * 40, "-1", "{{7*7}}", "a" * 300]


def test_malicious_query_strings_never_break_a_list_or_report_endpoint(db, people):
    safe = TestClient(app, raise_server_exceptions=False)
    token = safe.post(f"{API}/auth/login", json={"email": "super_admin@example.com", "password": PASSWORD}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    spec = app.openapi()
    failures = []
    for path, ops in spec["paths"].items():
        get = ops.get("get")
        if not get or "{" in path.replace("{screen}", "").replace("{report_id}", ""):
            continue
        if any(skip in path for skip in ("/export", "/file", "/download", "/templates/", "/sheet", "/devices", "/mail", "/chat")):
            continue
        names = [p["name"] for p in get.get("parameters", []) if p["in"] == "query" and p.get("schema", {}).get("type") in (None, "string")]
        url = path.replace("{screen}", "catalog-shift").replace("{report_id}", "leaveTrend")
        for payload in PAYLOADS:
            params = {name: payload for name in names}
            response = safe.get(f"{API}{url}", params=params, headers=headers)
            if response.status_code >= 500:
                failures.append((path, payload[:20], response.status_code))
    assert not failures, failures[:10]
    assert db.scalar(select(func.count()).select_from(Employee)) == 2  # nothing was dropped


def test_login_form_resists_injection_and_oversized_input(client, people):
    for email in ("' OR 1=1 --", "admin@example.com' --", "a" * 5000, '{"$ne": ""}'):
        response = client.post(f"{API}/auth/login", json={"email": email, "password": "' OR '1'='1"})
        assert response.status_code in (401, 422, 429)


# ---- transport hygiene ---------------------------------------------------------------------------------------------------


def test_responses_carry_security_headers_and_are_not_cached(client, auth):
    response = client.get(f"{API}/auth/me", headers=auth("employee"))
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"
    assert "no-store" in response.headers.get("cache-control", "")
    assert response.headers.get("referrer-policy") == "no-referrer"


def test_cors_allows_only_the_configured_origins(client):
    ok = client.options(f"{API}/auth/me", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    evil = client.options(f"{API}/auth/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in evil.headers


# ---- workbooks -------------------------------------------------------------------------------------------------------------


def test_a_workbook_that_unpacks_into_a_huge_file_is_refused():
    import io
    import zipfile

    from app.services import safe_zip

    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/sharedStrings.xml", "<si><t>a</t></si>" * 400_000)  # a few KB that unpack to about 7 MB, far denser than any sheet
    with pytest.raises(safe_zip.UnsafeWorkbook):
        safe_zip.check_workbook(bomb.getvalue())


def test_upload_parse_reports_an_unsafe_workbook_as_a_422(client, auth):
    import io
    import zipfile

    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/sharedStrings.xml", "<si><t>a</t></si>" * 400_000)
    response = client.post(f"{API}/uploads/parse", files={"file": ("a.xlsx", bomb.getvalue())}, headers=auth("hr_admin"))
    assert response.status_code == 422


def test_names_that_look_like_formulas_are_exported_as_text(db, people):
    import io

    import openpyxl

    from app.services import xlsx_import

    people["staff"].name = '=HYPERLINK("http://evil.example","click")'
    db.commit()
    content = xlsx_import.employees_workbook([people["staff"]], {})
    sheet = openpyxl.load_workbook(io.BytesIO(content)).active
    cells = [cell for row in sheet.iter_rows() for cell in row if isinstance(cell.value, str) and cell.value.startswith("=")]
    assert cells and all(cell.data_type == "s" for cell in cells)


def test_a_profile_photo_must_be_a_real_raster_picture(client, auth):
    mine = auth("employee")
    for image in ("data:image/svg+xml;base64,PHN2Zz48c2NyaXB0Pg==", "data:image/png;base64,AAAA", "data:image/png,not-base64", "data:text/html;base64,PGI+"):
        assert client.put(f"{API}/dashboard/ess/photo", json={"image": image}, headers=mine).status_code == 422, image


def test_the_device_key_is_not_readable_through_the_generic_settings_screen(client, auth, db, people):
    key = client.post(f"{API}/attendance/device-key/rotate", headers=auth("super_admin")).json()["key"]
    for role in ("super_admin", "developer", "hr_admin"):
        response = client.get(f"{API}/settings/biometric", headers=auth(role))
        assert response.status_code == 200 and key not in response.text and "deviceKey" not in response.text, role  # not the key, its hash or its hint
    for field in ("deviceKey", "deviceKeyHash", "deviceKeyHint"):
        client.put(f"{API}/settings/biometric", json={"values": {field: "attacker-chosen-key-value"}}, headers=auth("super_admin"))
    assert client.post(f"{API}/attendance/device-punches", json={"punches": []}, headers={"X-Device-Key": "attacker-chosen-key-value"}).status_code == 401
    assert client.post(f"{API}/attendance/device-punches", json={"punches": []}, headers={"X-Device-Key": key}).status_code == 200


def test_a_device_push_ignores_impossible_dates_and_a_refused_key_is_audited(client, db, people):
    from app.models import AuditLog

    key = client.post(f"{API}/attendance/device-key/rotate", headers={"Authorization": f"Bearer {client.post(f'{API}/auth/login', json={'email': 'super_admin@example.com', 'password': PASSWORD}).json()['access_token']}"}).json()["key"]
    bad = client.post(f"{API}/attendance/device-punches", json={"punches": [{"punch_code": "E-1", "timestamp": "2026-10-27 09:00:00"}]}, headers={"X-Device-Key": "wrong-key"})
    assert bad.status_code == 401
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "device_key_refused")) == 1
    odd = client.post(f"{API}/attendance/device-punches", json={"punches": [{"punch_code": "E-1", "timestamp": "2000-01-01 09:00:00"}, {"punch_code": "E-1", "timestamp": "2999-01-01 09:00:00"}]}, headers={"X-Device-Key": key})
    assert odd.status_code == 200 and odd.json()["ignored"] == 2


def test_an_import_workbook_cannot_hand_out_a_template_that_carries_access(client, auth, db, people):
    import io

    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["EmployeeCode", "FirstName", "LastName", "RoleTemplate"])
    sheet.append(["X-9", "New", "Person", TEMPLATE])
    buffer = io.BytesIO()
    book.save(buffer)
    sent = client.post(f"{API}/employees/import", files={"file": ("e.xlsx", buffer.getvalue())}, headers=auth("hr_admin"))
    assert sent.status_code == 403


def test_a_creating_hr_login_cannot_mint_a_login_with_a_template_that_carries_access(client, auth, db, people):
    made = client.post(f"{API}/employees", json={"name": "Backdoor", "username": "backdoor@example.com", "login_password": STRONG, "role_name": TEMPLATE}, headers=auth("hr_admin"))
    assert made.status_code == 403
    assert db.scalar(select(User).where(User.email == "backdoor@example.com")) is None


# ---- second hardening pass (2 Nov 2026) -------------------------------------------------------------------------------------------------------------------------

# Routes a visitor may reach without signing in: health, sign-in (and its two-factor steps, which carry their own short token), the password-setup link, Forgot Your Password?
# (it answers the same for every address and is limited per address and machine), the encrypted gateway (it checks the token inside) and the devices' own push (device key).
OPEN_ROUTES = {"/health", "/api/v1/auth/login", "/api/v1/auth/setup-password", "/api/v1/auth/forgot-password", "/api/v1/auth/2fa/verify", "/api/v1/auth/2fa/setup", "/api/v1/auth/2fa/enable", "/api/v1/g", "/api/v1/g/key", "/api/v1/attendance/device-punches"}


def test_every_route_needs_a_sign_in_except_the_open_ones(client):
    """A new route that forgot its permission check fails here: without a token each answers 401 (the only exceptions are named above)."""
    allowed_without_token = []
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            url = path
            for name in __import__("re").findall(r"\{(\w+)\}", path):
                url = url.replace("{" + name + "}", "1")
            answer = client.request(method.upper(), url, json={} if method != "get" else None)
            if answer.status_code != 401 and path not in OPEN_ROUTES:
                allowed_without_token.append(f"{method.upper()} {path} -> {answer.status_code}")
    assert allowed_without_token == []


def test_a_chunked_upload_over_the_limit_is_cut_off(client):
    """No Content-Length (chunked) used to slip past the size check: the body is now counted as it arrives."""
    def chunks():
        for _ in range(14):
            yield b"x" * (1024 * 1024)
    answer = client.post(f"{API}/auth/login", content=chunks(), headers={"Content-Type": "application/json"})
    assert answer.status_code == 413
    assert client.post(f"{API}/auth/login", json={"email": "a@b.co", "password": "x"}).status_code == 401  # normal calls are untouched


def test_api_answers_are_never_pages_and_production_adds_hsts(client, monkeypatch):
    answer = client.get(f"{API}/auth/login")
    assert "default-src 'none'" in answer.headers["content-security-policy"] and "geolocation=()" in answer.headers["permissions-policy"]
    assert "strict-transport-security" not in client.get("/health").headers  # only a production server says it
    from app.main import create_app

    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    try:
        production = TestClient(create_app())
        assert "max-age=31536000" in production.get("/health").headers["strict-transport-security"]
        assert production.get("/openapi.json").status_code == 404
        assert production.get(f"{API}/auth/me").status_code == 403  # a direct call is refused: the browser's calls go through the encrypted gateway
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_the_emailed_setup_link_points_only_at_a_configured_address(client, auth, db, people):
    from app.services import mailer

    sent = []
    people["staff"].username = "staff@example.com"
    db.commit()
    monkeypatch_targets = (mailer.enabled, mailer.queue)
    mailer.enabled = lambda _db: True  # type: ignore[assignment]
    mailer.queue = lambda _db, to, subject, body: sent.append(body)  # type: ignore[assignment]
    try:
        for origin in ("https://evil.example", "http://localhost:5173"):
            client.post(f"{API}/employees/password-links/email", json={"employee_ids": [people["staff"].id], "origin": origin}, headers=auth("super_admin"))
        assert "https://evil.example" not in "".join(sent) and any("http://localhost:5173/setup-password" in body for body in sent)
    finally:
        mailer.enabled, mailer.queue = monkeypatch_targets  # type: ignore[assignment]


def test_the_device_key_is_changed_only_by_a_post(client, auth, people):
    hr = auth("super_admin")
    first = client.post(f"{API}/attendance/device-key/rotate", headers=hr).json()["key"]
    read = client.get(f"{API}/attendance/device-key", params={"rotate": "true"}, headers=hr).json()
    assert read["hint"] == first[-4:] and "key" not in read  # a read never changes the key, and never shows it
    assert client.post(f"{API}/attendance/device-punches", json={"punches": []}, headers={"X-Device-Key": first}).status_code == 200
    rotated = client.post(f"{API}/attendance/device-key/rotate", headers=hr).json()["key"]
    assert rotated != first and client.get(f"{API}/attendance/device-key", headers=hr).json()["hint"] == rotated[-4:]
    assert client.post(f"{API}/attendance/device-key/rotate", headers=auth("employee")).status_code == 403


def test_an_employee_must_retype_the_password_to_open_their_own_payslip(client, auth, db, people):
    staff = people["staff"]
    db.add(Payslip(employee_id=staff.id, year=2026, month=9, payslip_type="Salary", gross=1, net=1, status="Approved"))
    db.commit()
    slip = db.scalar(select(Payslip.id))
    mine = auth("employee")
    assert client.get(f"{API}/payroll/payslips/{slip}", headers=mine).status_code == 403
    assert client.get(f"{API}/payroll/payslips/{slip}/document", headers=mine).status_code == 403
    assert client.post(f"{API}/payroll/payslips/{slip}/unlock", json={"password": "wrong-one"}, headers=mine).status_code == 400
    token = client.post(f"{API}/payroll/payslips/{slip}/unlock", json={"password": PASSWORD}, headers=mine).json()["token"]
    assert client.get(f"{API}/payroll/payslips/{slip}", headers={**mine, "X-Payslip-Token": token}).status_code == 200
    assert client.get(f"{API}/payroll/payslips/{slip}/document", headers={**mine, "X-Payslip-Token": token}).status_code == 200
    assert client.get(f"{API}/payroll/payslips/{slip + 1}", headers={**mine, "X-Payslip-Token": token}).status_code == 404


def test_forgot_password_mails_a_one_time_link_only_to_an_active_employee_login(client, db, people, monkeypatch):
    from app.services import mailer

    sent = []
    monkeypatch.setattr(mailer, "enabled", lambda db=None: True)
    monkeypatch.setattr(mailer, "queue", lambda session, to, subject, body: sent.append((to, body)))
    staff = db.scalar(select(User).where(User.employee_id == people["staff"].id))
    ask = lambda email: client.post(f"{API}/auth/forgot-password", json={"email": email})  # noqa: E731
    answers = {ask(staff.email).json()["detail"], ask("nobody@example.com").json()["detail"]}
    assert len(answers) == 1 and len(sent) == 1 and sent[0][0] == staff.email  # the answer never tells who has a login
    token = sent[0][1].split("token=")[1].split()[0]
    assert client.post(f"{API}/auth/setup-password", json={"token": token, "new_password": "BrandNew#Pass9"}).status_code == 200
    assert client.post(f"{API}/auth/setup-password", json={"token": token, "new_password": "Another#Pass9x"}).status_code == 400  # one time
    admin = db.scalar(select(User).where(User.role == "super_admin"))
    ask(admin.email)
    assert len(sent) == 1  # an administrator login gets no link

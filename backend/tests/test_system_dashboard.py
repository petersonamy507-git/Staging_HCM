"""The System dashboard: live computer and website readings for full access only, with no secrets in the answer."""

import json

from app.core.permissions import SYSTEM_DEVELOPER
from app.core.security import hash_password
from app.models import User
from app.services import request_meter
from app.services.system_log import classify
from tests.conftest import PASSWORD

API = "/api/v1/dashboard/system"


def test_the_meter_counts_calls_and_keeps_the_query_string_out():
    request_meter.reset()
    tick = request_meter.begin()
    request_meter.finish(tick, "GET", "/api/v1/employees?token=should-not-stick", 200)
    tick = request_meter.begin()
    request_meter.finish(tick, "POST", "/api/v1/payroll/run", 500)
    snap = request_meter.snapshot()
    assert snap["requests"] == 2 and snap["errors"] == 1 and snap["in_flight"] == 0
    assert "/api/v1/employees" in [row["path"] for row in snap["slowest"]]
    assert "token" not in json.dumps(snap) and all("?" not in row["path"] for row in snap["slowest"])
    assert classify("GET", "/dashboard/system", 200) is None
    assert classify("GET", "/dashboard/ess", 200) is not None


def test_full_access_and_the_developer_see_the_system_and_nobody_else_can_find_it(client, auth, db, people):
    db.add(User(email="dev.hidden@example.com", full_name="Hidden Developer", password_hash=hash_password(PASSWORD), role=SYSTEM_DEVELOPER))
    db.commit()
    admin = client.get(API, headers=auth("super_admin"))
    assert admin.status_code == 200, admin.text
    body = admin.json()
    assert body["host"]["memory"]["total_mb"] > 0
    assert body["host"]["cpu_count"] >= 1
    assert body["database"]["ok"] is True and body["database"]["engine"]
    assert "password" not in json.dumps(body).lower()
    assert "://" not in json.dumps(body)
    for role in ("hr_admin", "finance", "developer", "employee"):
        assert client.get(API, headers=auth(role)).status_code == 404, role
    assert client.get(API).status_code == 401
    signed = client.post("/api/v1/auth/login", json={"email": "dev.hidden@example.com", "password": PASSWORD})
    dev = {"Authorization": f"Bearer {signed.json()['access_token']}"}
    assert client.get(API, headers=dev).status_code == 200

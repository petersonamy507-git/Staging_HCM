"""The encrypted gateway: the page's calls travel as opaque POST /api/v1/g, and with GATEWAY_ONLY a direct call is refused unless it carries the developer's token."""

import json
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import serialization

from app.api.v1.endpoints.gateway import b64, unb64
from app.core.config import get_settings
from app.core.permissions import SYSTEM_DEVELOPER
from app.core.security import hash_password
from app.models import User
from tests.conftest import PASSWORD

API = "/api/v1"


class Page:
    """What the browser does: a fresh key pair against the server's public key, then sealed calls."""

    def __init__(self, client):
        self.client = client
        served = unb64(client.get(f"{API}/g/key").json()["key"])
        mine = ec.generate_private_key(ec.SECP256R1())
        shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), served))
        self.key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"", info=b"inoviohcm-gateway").derive(shared)  # the page gives an empty salt
        self.pub = b64(mine.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    def call(self, method, path, body=None, token=None, upload=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        plain = json.dumps({"m": method, "p": path, "h": headers, "b": None if body is None else json.dumps(body), "f": upload})
        iv = os.urandom(12)
        sent = self.client.post(f"{API}/g", json={"k": self.pub, "n": b64(iv), "d": b64(AESGCM(self.key).encrypt(iv, plain.encode(), None))})
        assert sent.status_code == 200, sent.text
        reply = sent.json()
        opened = json.loads(AESGCM(self.key).decrypt(unb64(reply["n"]), unb64(reply["d"]), None))
        return opened["s"], opened["h"], unb64(opened["b"])


def sign_in(client, role="employee"):
    response = client.post(f"{API}/auth/login", json={"email": f"{role}@example.com", "password": PASSWORD})
    return response.json()["access_token"]


def test_a_call_through_the_gateway_is_answered_like_a_direct_one(client, people):
    page = Page(client)
    status, headers, body = page.call("POST", "/auth/login", {"email": "employee@example.com", "password": PASSWORD})
    assert status == 200 and "application/json" in headers["content-type"]
    token = json.loads(body)["access_token"]
    status, _h, body = page.call("GET", "/auth/me", token=token)
    assert status == 200 and json.loads(body)["email"] == "employee@example.com"
    assert page.call("GET", "/auth/me")[0] == 401  # no token, the same answer a direct call gets
    assert page.call("GET", "/employees?page=1&size=5", token=token)[0] == 200  # a query string travels inside the envelope
    sent = client.post(f"{API}/g", json={"k": page.pub, "n": "AAAA", "d": "AAAA"})
    assert sent.status_code == 400  # not sealed with the shared key
    assert "employee@example.com" not in client.post(f"{API}/g", json={"k": page.pub, "n": "AAAA", "d": "AAAA"}).text


def test_what_the_wire_carries_shows_no_route_and_no_data(client, people):
    page = Page(client)
    token = sign_in(client)
    plain = json.dumps({"m": "GET", "p": "/employees?page=1&size=5", "h": {"Authorization": f"Bearer {token}"}, "b": None, "f": None})
    iv = os.urandom(12)
    envelope = {"k": page.pub, "n": b64(iv), "d": b64(AESGCM(page.key).encrypt(iv, plain.encode(), None))}
    wire = client.post(f"{API}/g", json=envelope)
    assert "employees" not in json.dumps(envelope) and "employees" not in wire.text and token not in json.dumps(envelope)


def test_the_gateway_refuses_itself_and_odd_addresses(client, people):
    page = Page(client)
    for path in ("/g", "/g/key", "//evil", "/../etc", "/employees/../auth/me", "\\x"):
        sent = None
        try:
            page.call("GET", path)
        except AssertionError as error:
            sent = str(error)
        assert sent is not None and "Could not read the request" in sent, path


def test_with_gateway_only_a_direct_call_needs_the_developers_token(client, auth, db, people, monkeypatch):
    db.add(User(email="dev.hidden@example.com", full_name="Hidden Developer", password_hash=hash_password(PASSWORD), role=SYSTEM_DEVELOPER))
    db.commit()
    employee, admin = auth("employee"), auth("super_admin")
    dev = client.post(f"{API}/auth/login", json={"email": "dev.hidden@example.com", "password": PASSWORD}).json()["access_token"]
    monkeypatch.setattr(get_settings(), "gateway_only", True)
    assert client.post(f"{API}/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 403  # even signing in goes through the gateway
    direct = client.get(f"{API}/auth/me", headers=employee)
    assert direct.status_code == 403 and direct.json()["detail"] == "Use the InovioHCM application."
    assert client.get(f"{API}/employees", headers=admin).status_code == 403  # an administrator's browser has no direct calls either
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {dev}"}).status_code == 200  # the developer sees plain calls
    page = Page(client)
    token = employee["Authorization"].split()[1]
    assert page.call("GET", "/auth/me", token=token)[0] == 200  # through the gateway, the same person is served
    assert client.post(f"{API}/attendance/device-punches", json={"punches": []}, headers={"X-Device-Key": "x"}).status_code == 401  # a device's own push is not the gateway's business
    assert client.post(f"{API}/g", json={"k": "x", "n": "x", "d": "x"}).status_code == 400


def test_a_file_travels_through_the_gateway(client, auth, people):
    page = Page(client)
    token = sign_in(client, "super_admin")
    status, _h, body = page.call("POST", "/attendance/device-punches/upload", token=token, upload={"name": "log.txt", "type": "text/plain", "data": b64(b"777\t2026-03-02 09:01:12\n")})
    assert status == 200 and json.loads(body)["unknown_code_count"] == 1  # the file reached the endpoint as an upload


def test_a_save_through_the_gateway_keeps_the_cookie_session_on_any_address_of_the_application(client, people):
    """A browser names its Origin on every POST; the page's address need not be in CORS_ORIGINS (an IP, the production domain), only be the address it was opened by."""
    page = Page(client)
    assert client.post(f"{API}/auth/login", json={"email": "employee@example.com", "password": PASSWORD}).status_code == 200  # sets the session cookie

    def refresh(origin):
        plain = json.dumps({"m": "POST", "p": "/auth/refresh", "h": {"X-Requested-With": "InovioHCM", "Content-Type": "application/json"}, "b": json.dumps({"remember": False}), "f": None})
        iv = os.urandom(12)
        sent = client.post(f"{API}/g", json={"k": page.pub, "n": b64(iv), "d": b64(AESGCM(page.key).encrypt(iv, plain.encode(), None))}, headers={"Origin": origin})
        reply = sent.json()
        return json.loads(AESGCM(page.key).decrypt(unb64(reply["n"]), unb64(reply["d"]), None))["s"]

    assert refresh("http://testserver") == 200
    assert refresh("https://evil.example") == 401

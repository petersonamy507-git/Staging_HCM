"""The encrypted gateway: the browser sends every call as one opaque `POST /api/v1/g`, so the Network tab of the browser shows no route, no parameters and no data.

The page and the server agree on a key per page load (ECDH P-256: the server's key is derived from JWT_SECRET, the page makes a fresh one, HKDF-SHA256 turns the shared
secret into an AES-256-GCM key; nothing is stored, so any worker can answer). The envelope `{k, n, d}` (page public key, iv, ciphertext) holds `{m, p, h, b, f}`: method,
path after /api/v1, the few headers the app uses, a JSON body, or one uploaded file. The call is then run inside the application as if it had come in directly, and the
answer `{s, h, b}` (status, content headers, body as base64) comes back encrypted the same way. Permissions are untouched: the call carries the person's own token.

With `GATEWAY_ONLY=true` the server refuses a direct call to any other /api/v1 route unless its token is the developer's (main.py), so only the developer's browser shows
readable calls. It hides the calls from a person's browser tools; it is not what protects the data (the server's permission checks are), and a page that can decrypt can be
made to show its own traffic, so it goes with blocking the inspector (decision 67).
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import secrets
from functools import lru_cache

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.services import system_log

router = APIRouter(tags=["gateway"])

MARK = secrets.token_hex(16)  # tells the application that a call came from the gateway (never leaves this process)
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
HEADERS_IN = {"authorization", "content-type", "x-screen-resolution", "accept-language", "x-payslip-token", "x-requested-with"}
HEADERS_OUT = ("content-type", "content-disposition")
MAX_ENVELOPE = 14 * 1024 * 1024
INFO = b"inoviohcm-gateway"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


@lru_cache
def _server_key() -> ec.EllipticCurvePrivateKey:
    secret = get_settings().jwt_secret
    seed = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"inoviohcm-gateway-key").derive(secret.encode())
    order = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551  # the P-256 group order
    return ec.derive_private_key(int.from_bytes(seed, "big") % (order - 1) + 1, ec.SECP256R1())


def _public_bytes() -> bytes:
    return _server_key().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def key_for(page_public: str) -> bytes:
    """The AES key this page and the server share (from the page's public key and the server's private key)."""
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(page_public))
    shared = _server_key().exchange(ec.ECDH(), peer)
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=INFO).derive(shared)


def is_internal(request: Request) -> bool:
    return hmac.compare_digest(request.headers.get("x-gateway-mark", ""), MARK)


@router.get("/g/key")
def gateway_key() -> dict[str, str]:
    """The server's public key for the key agreement (public by nature)."""
    return {"key": b64(_public_bytes())}


def _seal(key: bytes, reply: dict) -> JSONResponse:
    iv = secrets.token_bytes(12)
    return JSONResponse({"n": b64(iv), "d": b64(AESGCM(key).encrypt(iv, json.dumps(reply).encode(), None))})


def _bad_path(path: str) -> bool:
    return not path.startswith("/") or path.startswith("//") or "\\" in path or path == "/g" or path.startswith(("/g/", "/g?")) or ".." in path.split("?")[0].split("/") or any(ord(char) < 32 for char in path)


@router.post("/g")
async def gateway(request: Request) -> JSONResponse:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_ENVELOPE:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The request is too large.")
    try:
        envelope = await request.json()
        key = key_for(envelope["k"])
        inner = json.loads(AESGCM(key).decrypt(unb64(envelope["n"]), unb64(envelope["d"]), None))
        method, path = str(inner["m"]).upper(), str(inner["p"])
    except (ValueError, KeyError, TypeError, binascii.Error, InvalidTag):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not read the request.") from None
    if method not in METHODS or _bad_path(path):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not read the request.")
    headers = {name: str(value) for name, value in (inner.get("h") or {}).items() if name.lower() in HEADERS_IN}
    headers["x-gateway-mark"] = MARK
    headers["x-gateway-proto"] = request.url.scheme  # the inner call is plain http inside this process: the session cookie is marked Secure by how the browser really came in
    for name, sent in (("x-gateway-host", "host"), ("x-gateway-forwarded-host", "x-forwarded-host")):  # the address the browser asked for: the Origin of a save is checked against it
        if request.headers.get(sent):
            headers[name] = request.headers[sent]
    for name in ("cookie", "origin"):  # the browser's session cookie (HttpOnly: the page cannot put it in the envelope) and where the page says it is from
        if request.headers.get(name):
            headers[name] = request.headers[name]
    content, files = None, None
    try:
        if inner.get("f"):
            upload = inner["f"]
            files = {"file": (str(upload.get("name", "file"))[:200], unb64(upload["data"]), str(upload.get("type") or "application/octet-stream"))}
            headers.pop("content-type", None)
            headers.pop("Content-Type", None)
        elif inner.get("b") is not None:
            content = str(inner["b"]).encode()
            if not any(name.lower() == "content-type" for name in headers):
                headers["content-type"] = "application/json"  # a body is JSON unless the page said otherwise
    except (KeyError, TypeError, binascii.Error):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not read the request.") from None
    transport = httpx.ASGITransport(app=request.app, client=(system_log.client_ip(request) or "0.0.0.0", 0))
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway", timeout=300) as client:
        answer = await client.request(method, f"/api/v1{path}", headers=headers, content=content, files=files)
    reply = {"s": answer.status_code, "h": {name: answer.headers[name] for name in HEADERS_OUT if name in answer.headers}, "b": b64(answer.content)}
    sealed = _seal(key, reply)
    for cookie in answer.headers.get_list("set-cookie"):  # a sign-in or sign-out inside the envelope sets or clears the browser's session cookie
        sealed.headers.append("set-cookie", cookie)
    return sealed

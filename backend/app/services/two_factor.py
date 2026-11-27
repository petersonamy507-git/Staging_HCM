"""Two-factor sign-in with an authenticator app (TOTP, RFC 6238), set up by scanning a QR code.

A login that must use it (everybody by default, or only the full-access, HR and finance roles when `TWO_FACTOR_SCOPE=admins`) is made to set it up at its next sign-in; a login that is not forced may turn it on from the user menu. The password still
comes first: a correct password only opens the second step, it never opens the session by itself. The secret is kept encrypted with a key made from `JWT_SECRET`; recovery codes
(one-time, for a lost phone) are kept only as hashes. A code is accepted once: its time step is remembered, so a code that was seen cannot be used again."""

import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
from urllib.parse import quote

import segno
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.permissions import SYSTEM_DEVELOPER

ISSUER = "InovioHCM"
PERIOD, DIGITS, WINDOW = 30, 6, 1  # a 30-second code, one step either side for clock drift
USER_ROLE = "employee"  # the ordinary login: two-factor is optional for it
REQUIRED_ROLES = {"super_admin", "hr_admin", "finance"}  # system_developer (the hidden login) may turn it on but is not forced
RECOVERY_CODES = 10


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"inoviohcm-2fa|{get_settings().jwt_secret}".encode()).digest()))


def seal(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def unseal(stored: str) -> str:
    try:
        return _fernet().decrypt(stored.encode()).decode()
    except (InvalidToken, ValueError):
        return ""


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(value).zfill(DIGITS)


def check(secret: str, code: str, last_step: int = 0, now: float | None = None) -> int | None:
    """The time step the code belongs to, or None. A step at or before `last_step` (one already used) is refused."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != DIGITS or not secret:
        return None
    step_now = int((time.time() if now is None else now) // PERIOD)
    for step in range(step_now - WINDOW, step_now + WINDOW + 1):
        if step > last_step and hmac.compare_digest(_code(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, account: str) -> str:
    label = quote(f"{ISSUER}:{account}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"


def qr_svg(uri: str) -> str:
    """The QR code of the setup address as an SVG image (nothing is sent to any outside service)."""
    buffer = io.BytesIO()
    segno.make(uri, error="m").save(buffer, kind="svg", scale=6, border=2, xmldecl=False, svgns=True, nl=False)
    return buffer.getvalue().decode()


def new_recovery_codes() -> list[str]:
    return [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}".upper() for _ in range(RECOVERY_CODES)]


def _digest(code: str) -> str:
    return hashlib.sha256(f"inoviohcm-recovery|{code.strip().upper()}".encode()).hexdigest()


def hash_recovery(codes: list[str]) -> list[str]:
    return [_digest(code) for code in codes]


def use_recovery(stored: list[str] | None, code: str) -> list[str] | None:
    """The remaining hashes when `code` was one of them (it is spent), else None."""
    wanted = _digest(code)
    left = [item for item in (stored or []) if item != wanted]
    return left if len(left) != len(stored or []) else None


def required_for(user) -> bool:
    """Must this login use two-factor? Every role except the User role (`TWO_FACTOR_SCOPE=all`, the default) or only the admin roles (`admins`); the User role and the hidden developer login are never forced."""
    settings = get_settings()
    if not settings.two_factor_enforce or user.role in (SYSTEM_DEVELOPER, USER_ROLE):
        return False  # the User role (an ordinary employee login) is not forced; it may still turn it on from the user menu
    return settings.two_factor_scope.strip().lower() != "admins" or user.role in REQUIRED_ROLES

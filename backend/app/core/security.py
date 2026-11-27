import hashlib
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.core.config import get_settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(subject: str, extra: dict | None = None, remember: bool = False) -> str:
    settings = get_settings()
    if len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters.")
    now = datetime.now(timezone.utc)
    payload = {"sub": subject, "iat": now, "exp": now + (timedelta(days=settings.remember_token_days) if remember else timedelta(minutes=settings.access_token_minutes))}
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    settings = get_settings()
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


def password_fingerprint(password_hash: str) -> str:
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def login_token(user, remember: bool = False) -> str:
    """The token a sign-in (or refresh) hands out. The `pv` claim is checked on every request, so a password change or reset ends the sessions opened before it;
    `tv` is the login's token version, which Sign Out, a deactivation and a change of role move on."""
    return create_access_token(str(user.id), {"role": user.role, "pv": password_fingerprint(user.password_hash), "tv": user.token_version or 0}, remember=remember)


def create_setup_token(user, hours: int) -> str:
    """Single-use password-setup token. The `pwd` claim ties it to the current password hash, so it stops
    working as soon as a password has been set. It is not accepted as a login token (see `current_user`)."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user.id), "iat": now, "exp": now + timedelta(hours=hours), "purpose": "password-setup",
               "pwd": password_fingerprint(user.password_hash)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def setup_token_matches(payload: dict, user) -> bool:
    return payload.get("purpose") == "password-setup" and payload.get("pwd") == password_fingerprint(user.password_hash)


def create_mfa_token(user, minutes: int = 10) -> str:
    """The short token a correct password earns when the login uses (or must set up) two-factor. It only opens the two-factor calls and is not a login token (`current_user` refuses
    any token with a `purpose`). The `pwd` claim ties it to the current password."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user.id), "iat": now, "exp": now + timedelta(minutes=minutes), "purpose": "mfa", "pwd": password_fingerprint(user.password_hash)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def mfa_token_matches(payload: dict, user) -> bool:
    return payload.get("purpose") == "mfa" and payload.get("pwd") == password_fingerprint(user.password_hash)


def create_payslip_token(user, payslip_id: int, minutes: int = 10) -> str:
    """Earned by retyping the password to open one of one's own payslips; it opens only that payslip, for a few minutes, and is not a login token (`current_user` refuses any token with a `purpose`)."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user.id), "iat": now, "exp": now + timedelta(minutes=minutes), "purpose": "payslip", "slip": payslip_id, "pwd": password_fingerprint(user.password_hash)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def payslip_token_matches(token: str | None, user, payslip_id: int) -> bool:
    if not token:
        return False
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError:
        return False
    return payload.get("purpose") == "payslip" and payload.get("sub") == str(user.id) and payload.get("slip") == payslip_id and payload.get("pwd") == password_fingerprint(user.password_hash)

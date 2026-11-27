from typing import Callable
from urllib.parse import urlsplit

import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer

from sqlalchemy.orm import Session

from app.services import access, scope
from app.core.config import get_settings
from app.core.security import decode_access_token, password_fingerprint
from app.db.session import get_db
from app.models import User

oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)

# The browser's session: the sign-in token in a cookie that page scripts cannot read (HttpOnly), so a script injected into the page has nothing to steal.
# The cookie only counts together with the header below, which a page of another site cannot send (a cross-site form has no custom headers, and CORS lets only
# the application's own addresses send them), and never when the request names another site as its Origin. An API client keeps sending `Authorization: Bearer`.
SESSION_COOKIE = "inoviohcm_session"
SESSION_HEADER, SESSION_HEADER_VALUE = "x-requested-with", "InovioHCM"
COOKIE_PATH = "/api"


def _own_origin(request: Request) -> bool:
    origin = request.headers.get("origin", "")
    if not origin:
        return True
    if origin.rstrip("/") in get_settings().cors_list:
        return True
    # The page's own address: the Host the browser asked for. Behind a proxy that rewrites Host (the Vite development server, a reverse proxy) it is in
    # X-Forwarded-Host, and inside the encrypted gateway (whose inner call has its own Host) in the headers the gateway copies from the outer request.
    # Another site cannot forge these: its script may not send custom headers here (CORS), and the session header is required anyway.
    from app.api.v1.endpoints import gateway  # imported late, as in _secure

    names = ["host", "x-forwarded-host"] + (["x-gateway-host", "x-gateway-forwarded-host"] if gateway.is_internal(request) else [])
    hosts = {request.headers.get(name, "").split(",")[0].strip().lower() for name in names} - {""}
    return urlsplit(origin).netloc.lower() in hosts


def cookie_token(request: Request) -> str | None:
    """The session cookie's token, when the request is one the application's own page made."""
    token = request.cookies.get(SESSION_COOKIE)
    if token and request.headers.get(SESSION_HEADER, "") == SESSION_HEADER_VALUE and _own_origin(request):
        return token
    return None


def session_token(request: Request, bearer: str | None = Depends(oauth2)) -> str | None:
    """The sign-in token of a request: the Authorization header, else the browser's session cookie."""
    return bearer or cookie_token(request)


def _secure(request: Request) -> bool:
    settings = get_settings()
    if settings.session_cookie_secure is not None:
        return settings.session_cookie_secure
    from app.api.v1.endpoints import gateway  # imported late: the gateway imports nothing from here, but the endpoints package does

    forwarded = request.headers.get("x-gateway-proto", "") if gateway.is_internal(request) else ""
    return settings.app_env.strip().lower() == "production" or request.url.scheme == "https" or forwarded == "https"


def set_session_cookie(response: Response, request: Request, token: str, remember: bool) -> None:
    """Hand the browser its session. "Remember me" keeps the cookie as long as the token lasts; otherwise it goes when the browser is closed."""
    response.set_cookie(SESSION_COOKIE, token, max_age=get_settings().remember_token_days * 86400 if remember else None, path=COOKIE_PATH,
                        httponly=True, secure=_secure(request), samesite="strict")


def clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(SESSION_COOKIE, path=COOKIE_PATH, httponly=True, secure=_secure(request), samesite="strict")


def current_user(token: str | None = Depends(session_token), db: Session = Depends(get_db)) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", {"WWW-Authenticate": "Bearer"})
    if not token:
        raise unauthorized
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError:
        raise unauthorized from None
    if payload.get("purpose"):
        raise unauthorized  # e.g. a password-setup token is not a login token
    try:
        user = db.get(User, int(payload["sub"]))
    except (KeyError, TypeError, ValueError):
        raise unauthorized from None
    if not user or not user.is_active or payload.get("pv") != password_fingerprint(user.password_hash):
        raise unauthorized  # a token belongs to the password it was issued for: a change or reset of the password ends it
    if payload.get("tv", 0) != (user.token_version or 0):
        raise unauthorized  # issued before the person signed out (or the login was deactivated or given another role): Sign Out ends every session of the login
    user.effective = access.permissions_of(db, user)  # what this login may do, for the rest of the request
    scope.install(db, user)  # and which entities (employee groups) it may see
    return user


def require(permission: str) -> Callable[[User], User]:
    def checker(user: User = Depends(current_user)) -> User:
        if not access.allows(user, permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission {permission}")
        return user

    return checker


def require_any(*permissions: str) -> Callable[[User], User]:
    """Allow a login that holds at least one of `permissions`."""

    def checker(user: User = Depends(current_user)) -> User:
        if not any(access.allows(user, permission) for permission in permissions):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission {' or '.join(permissions)}")
        return user

    return checker

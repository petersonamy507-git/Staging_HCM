import threading
import time

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import clear_session_cookie, current_user, require, session_token, set_session_cookie
from app.core.permissions import ALL_ROLES, ROLE_PERMISSIONS, SYSTEM_DEVELOPER
from app.core.config import get_settings
from app.core.security import create_mfa_token, create_setup_token, decode_access_token, hash_password, login_token, mfa_token_matches, setup_token_matches, verify_password
from app.db.session import get_db
from app.models import Employee, User
from app.schemas.auth import ChangePassword, ForgotPassword, SetupPassword, LoginRequest, LoginResponse, MeOut, ResetPassword, TokenResponse, TwoFactorCode, TwoFactorDisable, TwoFactorSetupRequest, UserCreate, UserOut, UserUpdate, RefreshRequest
from app.schemas.common import Message
from app.services import access, audit, mailer, scope, system_log, two_factor

router = APIRouter(tags=["auth"])

BAD_LOGIN = HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password.")


# Failed sign-ins are counted per e-mail address AND machine: after MAX_FAILURES within WINDOW seconds that machine is refused for that address until the window passes.
# Somebody typing wrong passwords for a colleague's (or the administrator's) address therefore locks only their own machine out of it; the owner still signs in from theirs.
# The machine as a whole is limited too (IP_MAX_FAILURES), so it cannot try one password on every account. A request with no known address is counted per e-mail alone.
# The counters live in this process's memory, bounded: at most MAX_BUCKETS keys, the oldest dropped first, so made-up addresses cannot grow it without end.
MAX_FAILURES, IP_MAX_FAILURES, WINDOW = 5, 50, 15 * 60
MAX_BUCKETS = 20_000
_failures: dict[str, list[float]] = {}
_guard = threading.Lock()


def _note(store: dict[str, list[float]], key: str, stamp: float, window: float) -> None:
    """Add one event to a bucket (call with `_guard` held). The bucket moves to the end, and when the store is full the expired buckets go, then the oldest."""
    store[key] = [*store.pop(key, []), stamp]
    if len(store) > MAX_BUCKETS:
        for old in [name for name, stamps in store.items() if not stamps or stamp - stamps[-1] >= window]:
            del store[old]
        while len(store) > MAX_BUCKETS:
            del store[next(iter(store))]
_dummy_hash: list[str] = []


def _spend_hash_time(password: str) -> None:
    """A wrong e-mail takes as long as a wrong password, so the answer time does not tell which e-mails have a login."""
    if not _dummy_hash:
        _dummy_hash.append(hash_password("timing-only-password-1"))
    verify_password(password, _dummy_hash[0])


def _recent(key: str, now: float) -> list[float]:
    kept = [stamp for stamp in _failures.get(key, []) if now - stamp < WINDOW]
    if kept:
        _failures[key] = kept
    else:
        _failures.pop(key, None)
    return kept


def _authenticate(db: Session, email: str, password: str, ip: str = "") -> User:
    email = email.strip().lower()[:190]
    key = f"{email}|{ip}" if ip else email
    ip_key = f"ip:{ip}" if ip else ""
    now = time.monotonic()
    with _guard:
        for bucket, limit in ((key, MAX_FAILURES), (ip_key, IP_MAX_FAILURES)):
            recent = _recent(bucket, now) if bucket else []
            if len(recent) >= limit:
                wait = int(WINDOW - (now - recent[0])) + 1
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Too many failed sign-in attempts. Try again in {max(1, wait // 60)} minute(s).", headers={"Retry-After": str(wait)})
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.is_active:
        _spend_hash_time(password)
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        with _guard:
            for bucket in (key, ip_key):
                if bucket:
                    _note(_failures, bucket, now, WINDOW)
        raise BAD_LOGIN
    with _guard:
        _failures.pop(key, None)
    return user


@router.post("/auth/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> LoginResponse:
    try:
        user = _authenticate(db, body.email, body.password, system_log.client_ip(request))
    except HTTPException:
        system_log.try_record(db, request, None, "Login Failed", "LoginLogout", "Dashboard", "wrong e-mail or password, or locked out", name=body.email.strip().lower())
        db.commit()
        raise
    if user.totp_enabled:  # the password is right; the session opens only after the 6-digit code
        return LoginResponse(mfa_required=True, mfa_token=create_mfa_token(user))
    if two_factor.required_for(user):  # this role must set two-factor up before it gets in
        return LoginResponse(mfa_setup_required=True, mfa_token=create_mfa_token(user, 15))
    return _open_session(db, request, response, user, body.remember)


def _open_session(db: Session, request: Request, response: Response, user: User, remember: bool) -> LoginResponse:
    """The sign-in is complete: the token goes to the browser as an HttpOnly cookie (page scripts cannot read it) and, for API clients, in the answer."""
    audit.record(db, user, "login", "user", user.id)
    system_log.try_record(db, request, user, "Login", "LoginLogout", "Dashboard")
    db.commit()
    token = login_token(user, remember)
    set_session_cookie(response, request, token, remember)
    return LoginResponse(access_token=token)


def _mfa_user(db: Session, mfa_token: str, bearer: str | None) -> tuple[User, bool]:
    """Who a two-factor call is for: the person the sign-in's `mfa_token` names, or (already signed in) the bearer token's person. The flag says which."""
    bad = HTTPException(status.HTTP_401_UNAUTHORIZED, "This step has expired. Sign in again.")
    if mfa_token:
        try:
            payload = decode_access_token(mfa_token)
            user = db.get(User, int(payload["sub"]))
        except (jwt.PyJWTError, KeyError, TypeError, ValueError):
            raise bad from None
        if not user or not user.is_active or not mfa_token_matches(payload, user):
            raise bad
        return user, True
    return current_user(bearer, db), False


def _mfa_blocked(user: User) -> None:
    now = time.monotonic()
    with _guard:
        recent = _recent(f"mfa:{user.id}", now)
        if len(recent) >= MAX_FAILURES:
            wait = int(WINDOW - (now - recent[0])) + 1
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Too many wrong codes. Try again in {max(1, wait // 60)} minute(s).", headers={"Retry-After": str(wait)})


def _mfa_failed(db: Session, request: Request, user: User) -> None:
    with _guard:
        _note(_failures, f"mfa:{user.id}", time.monotonic(), WINDOW)
    system_log.try_record(db, request, None, "Login Failed", "LoginLogout", "Dashboard", "wrong two-factor code", name=user.email)
    db.commit()
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That code is not right. Try again.")


def _accept_code(user: User, code: str) -> bool:
    """The 6-digit code (once each) or an unused recovery code (spent when used). Changes `user` but does not commit."""
    secret = two_factor.unseal(user.totp_secret or "")
    step = two_factor.check(secret, code, user.totp_step)
    if step is not None:
        user.totp_step = step
        return True
    left = two_factor.use_recovery(user.totp_recovery, code)
    if left is not None:
        user.totp_recovery = left
        return True
    return False


@router.post("/auth/2fa/verify", response_model=LoginResponse)
def two_factor_verify(body: TwoFactorCode, request: Request, response: Response, db: Session = Depends(get_db)) -> LoginResponse:
    """Second step of a sign-in: the code from the authenticator app (or a recovery code) opens the session."""
    if not body.mfa_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This step has expired. Sign in again.")
    user, _ = _mfa_user(db, body.mfa_token, None)
    if not user.totp_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Two-factor sign-in is not on for this login.")
    _mfa_blocked(user)
    if not _accept_code(user, body.code):
        db.rollback()
        _mfa_failed(db, request, user)
    with _guard:
        _failures.pop(f"mfa:{user.id}", None)
    return _open_session(db, request, response, user, body.remember)


@router.post("/auth/2fa/setup")
def two_factor_setup(body: TwoFactorSetupRequest, bearer: str | None = Depends(session_token), db: Session = Depends(get_db)) -> dict:
    """Start setting two-factor up: a new secret and its QR code to scan. Nothing is on until /auth/2fa/enable accepts a code from the app."""
    user, _ = _mfa_user(db, body.mfa_token, bearer)
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already on. Turn it off first to set it up again.")
    # The page may ask twice at once (a reload, a second tab, React's double effect in development): lock the row so the second call waits and gets the same secret.
    # Handing out a new secret every time left the app with one QR code and the server with another, so every code was "wrong".
    db.refresh(user, with_for_update=True)
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already on. Turn it off first to set it up again.")
    secret = two_factor.unseal(user.totp_secret or "")
    if secret:
        db.rollback()  # a set-up is already waiting for its first code: show the same QR code again
    else:
        secret = two_factor.new_secret()
        user.totp_secret = two_factor.seal(secret)  # kept but not active until a code from the app is confirmed
        db.commit()
    uri = two_factor.otpauth_uri(secret, user.email)
    return {"secret": secret, "otpauth_uri": uri, "qr_svg": two_factor.qr_svg(uri)}


@router.post("/auth/2fa/enable")
def two_factor_enable(body: TwoFactorCode, request: Request, response: Response, bearer: str | None = Depends(session_token), db: Session = Depends(get_db)) -> dict:
    """Turn it on: the person proves the app works by entering a code. Returns the one-time recovery codes (shown only now) and, in the sign-in flow, the session token."""
    user, from_signin = _mfa_user(db, body.mfa_token, bearer)
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already on.")
    _mfa_blocked(user)
    secret = two_factor.unseal(user.totp_secret or "")
    step = two_factor.check(secret, body.code, user.totp_step)
    if not secret or step is None:
        _mfa_failed(db, request, user)
    codes = two_factor.new_recovery_codes()
    user.totp_enabled, user.totp_step, user.totp_recovery = True, step, two_factor.hash_recovery(codes)
    with _guard:
        _failures.pop(f"mfa:{user.id}", None)
    audit.record(db, user, "enable_2fa", "user", user.id)
    out: dict = {"recovery_codes": codes}
    if from_signin:
        out["access_token"] = _open_session(db, request, response, user, body.remember).access_token
    else:
        db.commit()
    return out


@router.post("/auth/2fa/disable", response_model=Message)
def two_factor_disable(body: TwoFactorDisable, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Message:
    """Turn it off again (the password and a current code are needed). A role that must use it cannot."""
    if two_factor.required_for(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Two-factor sign-in is required for your role and cannot be turned off.")
    if not user.totp_enabled:
        return Message(detail="Two-factor sign-in is already off.")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Password is incorrect.")
    _mfa_blocked(user)
    if not _accept_code(user, body.code):
        db.rollback()
        _mfa_failed(db, request, user)
    user.totp_enabled, user.totp_secret, user.totp_recovery, user.totp_step = False, None, None, 0
    audit.record(db, user, "disable_2fa", "user", user.id)
    db.commit()
    return Message(detail="Two-factor sign-in is off.")


@router.post("/users/{user_id}/two-factor/reset", response_model=Message)
def reset_two_factor(user_id: int, actor: User = Depends(require("write:user")), db: Session = Depends(get_db)) -> Message:
    """For a lost phone: clears the person's two-factor so they set it up again at their next sign-in (a required role is made to)."""
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    _developer_only(actor, target=user)
    _may_manage(actor, access.permissions_of(db, user))
    user.totp_enabled, user.totp_secret, user.totp_recovery, user.totp_step = False, None, None, 0
    audit.record(db, actor, "reset_2fa", "user", user.id)
    db.commit()
    return Message(detail="Two-factor sign-in was reset.")


@router.post("/auth/token", response_model=TokenResponse, include_in_schema=False)
def token(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> TokenResponse:
    user = _authenticate(db, form.username, form.password, system_log.client_ip(request))
    return TokenResponse(access_token=login_token(user))


@router.post("/auth/logout", response_model=Message)
def logout(request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Message:
    """Sign Out ends the login's sessions on the server: the token version moves on, so the token used here and every other token issued before now is refused from this
    moment (a copied token is worthless once its owner signs out). The browser's cookie is cleared and the Logout line of System Logs is written."""
    user.token_version = (user.token_version or 0) + 1
    audit.record(db, user, "logout", "user", user.id)
    system_log.try_record(db, request, user, "Logout", "LoginLogout", "Dashboard")
    db.commit()
    clear_session_cookie(response, request)
    return Message(detail="Signed out.")


@router.post("/auth/refresh", response_model=TokenResponse)
def refresh(body: RefreshRequest, request: Request, response: Response, user: User = Depends(current_user)) -> TokenResponse:
    """A fresh token for a signed-in person, so an open session never expires in the middle of their work."""
    token = login_token(user, body.remember)
    set_session_cookie(response, request, token, body.remember)
    return TokenResponse(access_token=token)


@router.get("/auth/me", response_model=MeOut)
def me(user: User = Depends(current_user)) -> MeOut:
    return MeOut(**UserOut.model_validate(user).model_dump(), permissions=sorted(user.effective), two_factor=user.totp_enabled, two_factor_required=two_factor.required_for(user), all_entities=not scope.is_limited(user))


@router.post("/auth/change-password", response_model=Message)
def change_password(body: ChangePassword, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Message:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect.")
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a different password.")
    user.password_hash = hash_password(body.new_password)
    audit.record(db, user, "change_password", "user", user.id)
    db.commit()
    return Message(detail="Password updated.")


RESET_LINK_HOURS = 1
RESET_TRIES, RESET_WINDOW = 3, 60 * 60  # per e-mail address and per machine, so the form cannot be used to flood somebody's inbox
_resets: dict[str, list[float]] = {}


@router.post("/auth/forgot-password", response_model=Message)
def forgot_password(body: ForgotPassword, request: Request, db: Session = Depends(get_db)) -> Message:
    """Forgot Your Password?: e-mails the login a one-hour, one-time link to set a new password. The answer is the same whether or not the address has a login (nothing tells who exists).

    Only an active `employee` login gets a link: a reset link sets the password, so it never reaches an HR, finance, developer or administrator login (those are reset by an administrator).
    The link stops working as soon as the password changes (`create_setup_token` is tied to the current password)."""
    if not mailer.enabled(db):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Email is not set up on this system, so a reset link cannot be sent. Ask HR or a super administrator to reset your password.")
    email = body.email.strip().lower()[:190]
    now = time.monotonic()
    ip = system_log.client_ip(request)
    with _guard:
        for key in (f"mail:{email}", f"ip:{ip}" if ip else ""):
            if not key:
                continue
            recent = [stamp for stamp in _resets.get(key, []) if now - stamp < RESET_WINDOW]
            if len(recent) >= RESET_TRIES:
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many reset requests. Try again in an hour.")
            _resets[key] = recent
            _note(_resets, key, now, RESET_WINDOW)
    user = db.scalar(select(User).where(User.email == email))
    if user and user.is_active and user.role == "employee":
        asked = body.origin.strip().rstrip("/")
        origin = asked if asked in get_settings().cors_list else mailer.config(db).app_url.rstrip("/")  # the link may point only at this application
        link = f"{origin}/setup-password?token={create_setup_token(user, RESET_LINK_HOURS)}"
        mailer.queue(db, user.email, f"Reset your {get_settings().app_name} password",
                     f"Dear {user.full_name},\n\nSomebody asked to reset the password of this login. Set a new one here (the link works once and expires in {RESET_LINK_HOURS} hour):\n"
                     f"{link}\n\nIf it was not you, ignore this message: your password stays as it is.\n")
        audit.record(db, user, "forgot_password", "user", user.id)
        db.commit()
    return Message(detail="If that email has a login, a link to set a new password has been sent to it.")


@router.post("/auth/setup-password", response_model=Message)
def setup_password(body: SetupPassword, db: Session = Depends(get_db)) -> Message:
    """Complete a password-setup link: sets the password and activates the login. The token works once."""
    invalid = HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid or has expired. Ask HR for a new one.")
    try:
        payload = decode_access_token(body.token)
        user = db.get(User, int(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise invalid from None
    if not user or not setup_token_matches(payload, user):
        raise invalid
    user.password_hash = hash_password(body.new_password)
    user.is_active = True
    audit.record(db, user, "setup_password", "user", user.id)
    db.commit()
    return Message(detail="Password set. You can sign in now.")


def _developer_only(actor: User, role: str | None = None, target: User | None = None) -> None:
    """The developer login is invisible to everybody else: it cannot be listed, found, created, changed or given by anyone who is not a developer (404, as if it did not exist)."""
    if access.is_developer(actor):
        return
    if role == SYSTEM_DEVELOPER or (target is not None and target.role == SYSTEM_DEVELOPER):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found." if target is not None else f"role must be one of {', '.join(ALL_ROLES)}")


def _may_manage(actor: User, permissions: set[str]) -> None:
    """Somebody who manages logins can only create, change or reset a login that has no more access than they have (beyond what every employee has), so write:user is never a way up."""
    if not access.may_hand_out(actor, permissions - set(ROLE_PERMISSIONS["employee"])):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only manage logins that have no more access than you have yourself.")


@router.get("/users", response_model=list[UserOut])
def list_users(actor: User = Depends(require("read:user")), db: Session = Depends(get_db)) -> list[User]:
    stmt = select(User).order_by(User.id)
    if not access.is_developer(actor):
        stmt = stmt.where(User.role != SYSTEM_DEVELOPER)
    return list(db.scalars(stmt))


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, actor: User = Depends(require("write:user")), db: Session = Depends(get_db)) -> User:
    _developer_only(actor, role=body.role)
    if body.role not in ALL_ROLES and body.role != SYSTEM_DEVELOPER:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"role must be one of {', '.join(ALL_ROLES)}")
    email = body.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with that email already exists.")
    wanted = set(ROLE_PERMISSIONS[body.role])
    employee = db.get(Employee, body.employee_id) if body.employee_id else None
    if employee is not None:
        wanted |= access.effective_for_employee(db, employee)
    _may_manage(actor, wanted)
    user = User(
        email=email,
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        role=body.role,
        employee_id=body.employee_id,
    )
    db.add(user)
    db.flush()
    audit.record(db, actor, "create", "user", user.id, {"role": user.role})
    db.commit()
    return user


@router.post("/users/{user_id}/reset-password", response_model=Message)
def reset_user_password(user_id: int, body: ResetPassword, actor: User = Depends(require("write:user")), db: Session = Depends(get_db)) -> Message:
    """Administrator-initiated reset. The password itself is never written to the audit log."""
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    _developer_only(actor, target=user)
    _may_manage(actor, access.permissions_of(db, user))
    user.password_hash = hash_password(body.new_password)
    audit.record(db, actor, "reset_password", "user", user.id)
    db.commit()
    return Message(detail="Password reset.")


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, actor: User = Depends(require("write:user")), db: Session = Depends(get_db)) -> User:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    _developer_only(actor, role=body.model_dump(exclude_unset=True).get("role"), target=user)
    changes = body.model_dump(exclude_unset=True)
    if "role" in changes and changes["role"] not in ALL_ROLES and changes["role"] != SYSTEM_DEVELOPER:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"role must be one of {', '.join(ALL_ROLES)}")
    _may_manage(actor, access.permissions_of(db, user) | (set(ROLE_PERMISSIONS[changes["role"]]) if "role" in changes else set()))
    if changes.get("is_active") is False or ("role" in changes and changes["role"] != user.role):
        user.token_version = (user.token_version or 0) + 1  # a deactivated login, or one given another role, starts again from a new sign-in
    for key, value in changes.items():
        setattr(user, key, value)
    audit.record(db, actor, "update", "user", user.id, changes)
    db.commit()
    return user

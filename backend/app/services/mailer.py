"""Email copies of notifications and the other mail the application sends (optional).

The mail server comes from Organization > Email Settings (kept in the database, the password encrypted) or, when nothing is saved
there, from the ``SMTP_*`` values of ``backend/.env``. Nothing is sent while no mail server is set up. A message is queued on the
database session while a request runs and is only sent after that session commits, so a request that fails (and rolls back) never
emails anybody. Sending happens on a background thread, so a slow mail server never slows the application down.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import smtplib
import socket
import ssl
import threading
from dataclasses import dataclass
from email.message import EmailMessage

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core.config import get_settings

log = logging.getLogger("inoviohcm.mail")
_KEY = "outgoing_email"
_CONFIG = "outgoing_email_config"
SCREEN = "secret:email"  # a screen the generic /settings endpoints refuse: it holds the mail password


@dataclass(frozen=True)
class Config:
    host: str = ""
    port: int = 587
    user: str = ""
    password: str = ""
    sender: str = ""
    starttls: bool = True
    app_url: str = ""
    source: str = "none"  # "app" (Email Settings), "env" (backend/.env) or "none"


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"inoviohcm-mail|{get_settings().jwt_secret}".encode()).digest()))


def seal(password: str) -> str:
    """The mail password as it is stored: encrypted with a key made from the application secret."""
    return _fernet().encrypt(password.encode()).decode() if password else ""


def unseal(stored: str) -> str:
    try:
        return _fernet().decrypt(stored.encode()).decode() if stored else ""
    except InvalidToken:
        log.warning("The saved mail password cannot be read (the application secret changed?). Enter it again in Email Settings.")
        return ""


def saved(db: Session) -> dict[str, str]:
    from app.models import SettingValue

    return {row.field: row.value for row in db.scalars(select(SettingValue).where(SettingValue.screen == SCREEN))}


def config(db: Session | None = None) -> Config:
    """The mail server in use: the one saved in Email Settings, else the one of backend/.env, else none."""
    env = get_settings()
    values = saved(db) if db is not None else {}
    if values.get("host", "").strip():
        try:
            port = int(values.get("port") or 587)
        except ValueError:
            port = 587
        return Config(values["host"].strip(), port, values.get("user", "").strip(), unseal(values.get("password", "")), values.get("sender", "").strip(),
                      values.get("starttls", "Yes") != "No", values.get("app_url", "").strip() or env.app_url, "app")
    if env.smtp_host.strip():
        return Config(env.smtp_host.strip(), env.smtp_port, env.smtp_user, env.smtp_password, env.smtp_from, env.smtp_starttls, env.app_url, "env")
    return Config(app_url=env.app_url)


def enabled(db: Session | None = None) -> bool:
    return bool(config(db).host)


def queue(session: Session, to: str, subject: str, body: str) -> None:
    """Remember one message on the session; it goes out when the session commits."""
    if to and "@" in to:
        settings = config(session)
        if settings.host:
            session.info.setdefault(_KEY, []).append((to, subject, body))
            session.info[_CONFIG] = settings


def explain(problem: Exception) -> str:
    """What went wrong with the mail server, in words for the person setting it up (never the password)."""
    if isinstance(problem, smtplib.SMTPAuthenticationError):
        return "The mail server refused the user name or password. For Gmail or Microsoft 365 use an app password, not the account password."
    if isinstance(problem, smtplib.SMTPSenderRefused):
        return "The mail server refused the From address. Use an address this account is allowed to send from."
    if isinstance(problem, smtplib.SMTPRecipientsRefused):
        return "The mail server refused the recipient address."
    if isinstance(problem, smtplib.SMTPNotSupportedError):
        return "The mail server does not support this kind of connection or login. Check the port and the Secure connection (STARTTLS) switch."
    if isinstance(problem, (socket.timeout, TimeoutError)):
        return "The mail server did not answer in time. Check the host and port, and that this computer can reach it."
    if isinstance(problem, socket.gaierror):
        return "The mail server address was not found. Check the host name."
    if isinstance(problem, ConnectionRefusedError):
        return "The mail server refused the connection. Check the port."
    if isinstance(problem, ssl.SSLError):
        return "The secure connection to the mail server failed. Try the other port (587 with STARTTLS, or 465) or switch STARTTLS."
    if isinstance(problem, smtplib.SMTPException):
        return f"The mail server answered with an error: {str(problem)[:160]}"
    return f"Could not reach the mail server: {str(problem)[:160]}"


def _connect(settings: Config) -> smtplib.SMTP:
    if settings.port == 465:
        return smtplib.SMTP_SSL(settings.host, settings.port, timeout=20, context=ssl.create_default_context())
    server = smtplib.SMTP(settings.host, settings.port, timeout=20)
    if settings.starttls:
        server.starttls(context=ssl.create_default_context())
    return server


def deliver(messages: list[tuple[str, str, str]], settings: Config | None = None) -> int:
    """Send messages now (used by the background thread). Returns how many were accepted; failures are logged, never raised."""
    settings = settings or config()
    sent = 0
    try:
        with _connect(settings) as server:
            if settings.user:
                server.login(settings.user, settings.password)
            for to, subject, body in messages:
                message = EmailMessage()
                message["From"], message["To"], message["Subject"] = settings.sender or settings.user, to, subject
                message.set_content(body + (f"\n\nOpen {settings.app_url}" if settings.app_url else ""))
                try:
                    server.send_message(message)
                    sent += 1
                except smtplib.SMTPException as problem:
                    log.warning("Could not email %s: %s", to, problem)
    except (OSError, smtplib.SMTPException) as problem:
        log.warning("Mail server unavailable: %s", problem)
    return sent


def send_test(settings: Config, to: str, subject: str, body: str) -> str:
    """Send one message right now and say how it went: empty text means it was accepted, otherwise the reason it was not."""
    if not settings.host:
        return "Enter the mail server (host) first."
    try:
        with _connect(settings) as server:
            if settings.user:
                server.login(settings.user, settings.password)
            message = EmailMessage()
            message["From"], message["To"], message["Subject"] = settings.sender or settings.user, to, subject
            message.set_content(body)
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as problem:
        return explain(problem)
    return ""


@event.listens_for(Session, "after_commit")
def _send_after_commit(session: Session) -> None:
    messages = session.info.pop(_KEY, None)
    settings = session.info.pop(_CONFIG, None)
    if messages:
        threading.Thread(target=deliver, args=(messages, settings), daemon=True, name="inoviohcm-mail").start()


@event.listens_for(Session, "after_rollback")
def _forget_after_rollback(session: Session) -> None:
    session.info.pop(_KEY, None)
    session.info.pop(_CONFIG, None)

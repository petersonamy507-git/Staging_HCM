"""Email Settings: the mail server the application sends from (Organization > Organization Settings > Email Settings)."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_db, require
from app.core.config import get_settings
from app.models import SettingValue, User
from app.services import audit, mailer

router = APIRouter(prefix="/mail", tags=["mail"])

ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class MailIn(BaseModel):
    host: str = Field(default="", max_length=190)
    port: int = Field(default=587, ge=1, le=65535)
    user: str = Field(default="", max_length=190)
    password: str | None = Field(default=None, max_length=300)  # None keeps the saved password; "" clears it
    sender: str = Field(default="", max_length=190)
    starttls: bool = True
    app_url: str = Field(default="", max_length=200)


class TestIn(MailIn):
    to: str = Field(max_length=190)


def _clean(body: MailIn) -> MailIn:
    host = body.host.strip()
    if host and (" " in host or "/" in host or "@" in host):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Mail server: enter the host name only, for example smtp.gmail.com.")
    if body.sender.strip() and not ADDRESS.match(body.sender.strip()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "From address: enter an email address such as hr@yourcompany.com.")
    if body.app_url.strip() and not body.app_url.strip().startswith(("http://", "https://")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Application address: start with http:// or https://.")
    return body


def _shown(db: Session) -> dict:
    settings = mailer.config(db)
    values = mailer.saved(db)
    return {
        "host": settings.host, "port": settings.port, "user": settings.user, "sender": settings.sender, "starttls": settings.starttls, "app_url": settings.app_url,
        "password_set": bool(settings.password), "source": settings.source, "enabled": bool(settings.host), "saved": bool(values.get("host", "").strip()),
        "env_host": get_settings().smtp_host.strip(),
    }


@router.get("/settings")
def get_mail_settings(_: User = Depends(require("read:setting")), db: Session = Depends(get_db)) -> dict:
    """The mail server in use. The password is never sent back, only whether one is saved."""
    return _shown(db)


@router.get("/status")
def mail_status(_: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, bool | str]:
    settings = mailer.config(db)
    return {"enabled": bool(settings.host), "source": settings.source}


@router.put("/settings")
def save_mail_settings(body: MailIn, actor: User = Depends(require("write:setting")), db: Session = Depends(get_db)) -> dict:
    body = _clean(body)
    existing = {row.field: row for row in db.scalars(select(SettingValue).where(SettingValue.screen == mailer.SCREEN))}
    values = {"host": body.host.strip(), "port": str(body.port), "user": body.user.strip(), "sender": body.sender.strip(), "starttls": "Yes" if body.starttls else "No", "app_url": body.app_url.strip()}
    if body.password is not None:
        values["password"] = mailer.seal(body.password)
    for field, value in values.items():
        if field in existing:
            existing[field].value = value
        else:
            db.add(SettingValue(screen=mailer.SCREEN, field=field, value=value))
    audit.record(db, actor, "update", "setting:email", "email", {"host": values["host"], "port": values["port"], "user": values["user"], "password_changed": body.password is not None})  # never the password
    db.commit()
    return _shown(db)


@router.post("/test")
def send_test_email(body: TestIn, actor: User = Depends(require("write:setting")), db: Session = Depends(get_db)) -> dict[str, bool | str]:
    """Send one message with the values on the form (saved or not) and say whether the mail server accepted it."""
    body = _clean(body)
    if not ADDRESS.match(body.to.strip()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Send test to: enter an email address.")
    current = mailer.config(db)
    settings = mailer.Config(body.host.strip(), body.port, body.user.strip(), current.password if body.password is None else body.password, body.sender.strip(), body.starttls,
                             body.app_url.strip(), "app")
    app_name = get_settings().app_name
    problem = mailer.send_test(settings, body.to.strip(), f"{app_name}: test email", f"This is a test email from {app_name}.\n\nIf you can read it, the mail server is set up correctly.")
    audit.record(db, actor, "mail_test", "setting:email", "email", {"to": body.to.strip(), "ok": not problem})
    db.commit()
    return {"ok": not problem, "message": problem or f"The mail server accepted the test email for {body.to.strip()}."}

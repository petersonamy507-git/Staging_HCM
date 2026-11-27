"""Email copies: only with SMTP configured, only after the commit, never after a rollback."""

import pytest

from app.core.config import get_settings
from app.services import mailer, notifications


@pytest.fixture()
def smtp(monkeypatch):
    sent = []
    monkeypatch.setattr(get_settings(), "smtp_host", "mail.example.com")
    monkeypatch.setattr(mailer.threading, "Thread", lambda target, args, **kw: type("T", (), {"start": lambda self: sent.extend(args[0])})())
    return sent


def test_nothing_is_queued_without_smtp(db, people):
    notifications.push(db, [people["staff"].id and 1], "Hello", "Body")
    assert "outgoing_email" not in db.info


def test_emails_go_out_after_commit_only(db, people, smtp):
    from app.models import User

    user = db.query(User).filter_by(role="employee").one()
    notifications.push(db, [user.id], "Your leave was approved", "By your manager.")
    assert smtp == []  # not yet: the transaction is still open
    db.commit()
    assert smtp == [(user.email, "Your leave was approved", "By your manager.")]


def test_a_rollback_sends_nothing(db, people, smtp):
    from app.models import User

    user = db.query(User).filter_by(role="employee").one()
    notifications.push(db, [user.id], "Never sent", "")
    db.rollback()
    db.commit()
    assert smtp == []

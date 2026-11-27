"""Email Settings: the mail server is saved in the application (password encrypted, never sent back) and every email uses it."""

from sqlalchemy import select

from app.models import SettingValue, User
from app.services import mailer, notifications

URL = "/api/v1/mail/settings"
FORM = {"host": "smtp.example.com", "port": 587, "user": "hr@example.com", "password": "S3cret-app-password", "sender": "hr@example.com", "starttls": True, "app_url": "http://hr.example.com"}


def test_nothing_is_set_up_at_first(client, auth):
    shown = client.get(URL, headers=auth("super_admin")).json()
    assert shown["enabled"] is False and shown["source"] == "none" and shown["password_set"] is False


def test_the_settings_are_saved_without_ever_sending_the_password_back(client, auth, db):
    hr = auth("super_admin")
    saved = client.put(URL, json=FORM, headers=hr)
    assert saved.status_code == 200
    body = saved.json()
    assert (body["host"], body["port"], body["user"], body["source"], body["enabled"], body["password_set"]) == ("smtp.example.com", 587, "hr@example.com", "app", True, True)
    assert "S3cret" not in saved.text and "S3cret" not in client.get(URL, headers=hr).text
    stored = {row.field: row.value for row in db.scalars(select(SettingValue).where(SettingValue.screen == mailer.SCREEN))}
    assert stored["password"] and "S3cret" not in stored["password"]  # encrypted at rest
    assert mailer.config(db).password == "S3cret-app-password"
    # a save that leaves the password out keeps it; an empty one clears it
    client.put(URL, json={**FORM, "password": None, "port": 465}, headers=hr)
    db.expire_all()
    assert mailer.config(db).password == "S3cret-app-password" and mailer.config(db).port == 465
    assert client.put(URL, json={**FORM, "password": ""}, headers=hr).json()["password_set"] is False


def test_the_generic_settings_endpoints_do_not_reveal_or_change_it(client, auth):
    hr = auth("super_admin")
    client.put(URL, json=FORM, headers=hr)
    assert client.get(f"/api/v1/settings/{mailer.SCREEN}", headers=hr).status_code == 403
    assert client.put(f"/api/v1/settings/{mailer.SCREEN}", json={"values": {"host": "evil.example.com"}}, headers=hr).status_code == 403


def test_only_those_who_manage_settings_may_change_it(client, auth):
    assert client.put(URL, json=FORM, headers=auth("employee")).status_code == 403
    assert client.get(URL, headers=auth("employee")).status_code == 403
    assert client.post("/api/v1/mail/test", json={**FORM, "to": "me@example.com"}, headers=auth("employee")).status_code == 403
    assert client.get("/api/v1/mail/status", headers=auth("employee")).json() == {"enabled": False, "source": "none"}


def test_wrong_values_are_refused_in_words(client, auth):
    hr = auth("super_admin")
    assert "host name only" in client.put(URL, json={**FORM, "host": "smtp://smtp.example.com"}, headers=hr).json()["detail"]
    assert "From address" in client.put(URL, json={**FORM, "sender": "not an address"}, headers=hr).json()["detail"]
    assert "http://" in client.put(URL, json={**FORM, "app_url": "hr.example.com"}, headers=hr).json()["detail"]
    assert client.put(URL, json={**FORM, "port": 0}, headers=hr).status_code == 422


def test_emails_use_the_saved_server(client, auth, db, people, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer.threading, "Thread", lambda target, args, **kw: type("T", (), {"start": lambda self: sent.append(args)})())
    client.put(URL, json=FORM, headers=auth("super_admin"))
    user = db.query(User).filter_by(role="employee").one()
    notifications.push(db, [user.id], "Your leave was approved", "By your manager.")
    db.commit()
    messages, settings = sent[-1]
    assert messages == [(user.email, "Your leave was approved", "By your manager.")]
    assert (settings.host, settings.user, settings.password, settings.source) == ("smtp.example.com", "hr@example.com", "S3cret-app-password", "app")


def test_the_test_email_says_whether_the_server_accepted_it(client, auth, monkeypatch):
    hr = auth("super_admin")
    client.put(URL, json=FORM, headers=hr)
    seen = []
    monkeypatch.setattr(mailer, "send_test", lambda settings, to, subject, body: (seen.append((settings.host, settings.password, to)) or ""))
    ok = client.post("/api/v1/mail/test", json={**FORM, "password": None, "to": "me@example.com"}, headers=hr).json()
    assert ok["ok"] is True and "me@example.com" in ok["message"]
    assert seen == [("smtp.example.com", "S3cret-app-password", "me@example.com")]  # the saved password is used when the form leaves it empty
    monkeypatch.setattr(mailer, "send_test", lambda *args: "The mail server refused the user name or password.")
    bad = client.post("/api/v1/mail/test", json={**FORM, "to": "me@example.com"}, headers=hr).json()
    assert bad == {"ok": False, "message": "The mail server refused the user name or password."}
    assert client.post("/api/v1/mail/test", json={**FORM, "to": "nobody"}, headers=hr).status_code == 422


def test_server_problems_are_explained():
    import smtplib

    assert "app password" in mailer.explain(smtplib.SMTPAuthenticationError(535, b"bad"))
    assert "not found" in mailer.explain(__import__("socket").gaierror())
    assert "refused the connection" in mailer.explain(ConnectionRefusedError())
    assert mailer.send_test(mailer.Config(), "me@example.com", "s", "b") == "Enter the mail server (host) first."

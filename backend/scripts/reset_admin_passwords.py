"""Give the administrator and HR-admin logins one new password, typed by you.

    python backend/scripts/reset_admin_passwords.py            # the twelve logins listed below
    python backend/scripts/reset_admin_passwords.py a@x.com b@y.com   # only these logins

The password is asked for twice, never shown, never written to a file or to the audit log, and must pass the same rule as the application (at least 8 characters with a
letter and a number, not a common one). Each change leaves an audit line without the password. The hidden developer login is never touched. Tell the people their
password changed, and ask them to change it after the first sign-in.
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.db.session import open_session  # noqa: E402
from app.models import User  # noqa: E402
from app.schemas.auth import strong_password  # noqa: E402
from app.services import access, audit  # noqa: E402

EMAILS = [
    "dinesh.bhatia@inoviotech.com", "ghazal.kalwar@theapex-solutions.com", "mansoor.ahmed@inoviotech.com", "alihaider@inoviotech.com", "muhammad.umair@inoviotech.com",
    "uzzam.tasleem@inoviotech.com", "abdul.basit.aziz@thejdtech.com", "kamal.khan@oriontechstudios.com", "misbah.fahad@inoviotech.com", "m.hamza@ink-blazestudios.com",
    "ibrahim.aziz@inoviotech.com", "zion@codifieddigitalstudio.com",
]


def main(argv: list[str]) -> int:
    emails = [item.strip().lower() for item in (argv or EMAILS) if item.strip()]
    password = getpass.getpass("New password for these logins: ")
    if password != getpass.getpass("Again: "):
        print("The passwords differ. Nothing was saved.")
        return 1
    try:
        if len(password) < 8:
            raise ValueError("must be at least 8 characters")
        strong_password(password)
    except ValueError as problem:
        print(f"That password {problem}. Nothing was saved.")
        return 1
    db = open_session()
    done, missing = [], []
    for email in emails:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        if user is None or access.is_developer(user):
            missing.append(email)
            continue
        user.password_hash = hash_password(password)
        audit.record(db, None, "reset_password", "user", user.id, {"because": "reset_admin_passwords.py"})
        done.append(email)
    db.commit()
    print(f"Password changed for {len(done)} login(s):")
    for email in done:
        print("  ", email)
    if missing:
        print("Not found (nothing changed):", ", ".join(missing))
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

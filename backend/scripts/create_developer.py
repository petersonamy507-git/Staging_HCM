"""Create (or reset the password of) the hidden developer login.

    python backend/scripts/create_developer.py developer@example.com "Full Name"

The password is asked for twice and never shown or logged. The developer login has every permission and the Database screen, has no employee record, and does not
appear in the user list, the audit log or the system logs of anybody else (decision 65). Running it again for the same e-mail sets a new password.
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.core.permissions import SYSTEM_DEVELOPER  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import open_session  # noqa: E402
from app.models import User  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    email, name = argv[0].strip().lower(), argv[1].strip()
    password = getpass.getpass("Password (at least 10 characters): ")
    if len(password) < 10 or password != getpass.getpass("Again: "):
        print("The passwords differ or are shorter than 10 characters. Nothing was saved.")
        return 1
    db = open_session()
    user = db.scalar(select(User).where(User.email == email))
    if user is not None and user.role != SYSTEM_DEVELOPER:
        print(f"{email} is an ordinary login. Use another e-mail for the developer. Nothing was saved.")
        return 1
    if user is None:
        db.add(User(email=email, full_name=name, password_hash=hash_password(password), role=SYSTEM_DEVELOPER))
        print(f"Developer login {email} created.")
    else:
        user.password_hash, user.full_name, user.is_active = hash_password(password), name, True
        print(f"Developer login {email} updated with the new password.")
    db.commit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

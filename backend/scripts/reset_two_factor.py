"""Clear the two-factor sign-in of logins whose phone was lost, so they set it up again at their next sign-in.

    python backend/scripts/reset_two_factor.py person@company.com [other@company.com ...]

Use it when nobody who can sign in is left to do it from the application (an administrator can also call POST /users/{id}/two-factor/reset). The password is not touched. A login of a
role that must use two-factor (full access, HR, finance) is asked to set it up again at its next sign-in; every other login is back to a plain sign-in. Each reset leaves an audit line.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from app.db.session import open_session  # noqa: E402
from app.models import User  # noqa: E402
from app.services import audit  # noqa: E402


def main(emails: list[str]) -> int:
    if not emails:
        print(__doc__)
        return 2
    db = open_session()
    try:
        for email in emails:
            user = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
            if not user:
                print(f"No login with the address {email}")
                continue
            user.totp_enabled, user.totp_secret, user.totp_recovery, user.totp_step = False, None, None, 0
            audit.record(db, None, "reset_2fa", "user", user.id, {"because": "reset_two_factor.py"})
            print(f"Two-factor cleared for {user.email}")
        db.commit()
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

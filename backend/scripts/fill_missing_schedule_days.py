"""Fill blank days on every schedule template (weekday = usual shift, weekend = OFF)."""
from __future__ import annotations

import json
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services import audit, report_import


def main() -> int:
    engine = create_engine(get_settings().sqlalchemy_url)
    with Session(engine) as db:
        changed = report_import.fill_missing_schedule_days(db, actor="Schedule repair")
        if changed:
            audit.record(
                db, None, "repair", "schedule", "fill_missing_days",
                {"templates": len(changed), "days_filled": sum(row["filled"] for row in changed)},
            )
            db.commit()
        print(json.dumps({
            "templates_fixed": len(changed),
            "days_filled": sum(row["filled"] for row in changed),
            "items": changed,
        }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Turn weekday OFF days into the schedule's usual shift, then rebuild attendance from device punches.

Hand-copied November templates marked Tue/Wed as OFF because those day numbers were weekends in October.
Weekdays become the usual shift; Saturday and Sunday stay OFF. Device punches are re-grouped so night-shift
Time Out lands on the right day, then statuses are refreshed.
"""
from __future__ import annotations

import json
import sys
from calendar import monthrange
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services import audit, report_import


def main() -> int:
    engine = create_engine(get_settings().sqlalchemy_url)
    with Session(engine) as db:
        changed = report_import.fix_weekday_off_days(db, actor="Weekday OFF repair")
        if not changed:
            print(json.dumps({"templates_fixed": 0, "days_fixed": 0, "rebuild": None}, indent=2))
            return 0
        months = sorted({(row["year"], row["month"]) for row in changed})
        start = min(date(year, month, 1) for year, month in months)
        end = max(date(year, month, monthrange(year, month)[1]) for year, month in months)
        rebuild = report_import.rebuild_attendance_from_device_punches(db, start, end, actor="Weekday OFF repair")
        audit.record(
            db, None, "repair", "schedule", "fix_weekday_off",
            {
                "templates": len(changed),
                "days_fixed": sum(row["fixed"] for row in changed),
                "months": [f"{y}-{m:02d}" for y, m in months],
                "rebuild_employees": rebuild.get("employees", 0),
                "rebuild_days": rebuild.get("days_saved", 0),
            },
        )
        db.commit()
        print(json.dumps({
            "templates_fixed": len(changed),
            "days_fixed": sum(row["fixed"] for row in changed),
            "months": [f"{y}-{m:02d}" for y, m in months],
            "rebuild": {
                "employees": rebuild.get("employees", 0),
                "days_saved": rebuild.get("days_saved", 0),
                "raw_punches": rebuild.get("raw", 0),
                "from": str(rebuild.get("from") or ""),
                "to": str(rebuild.get("to") or ""),
            },
            "items": changed,
        }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())

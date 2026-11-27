"""Import FlowHCM Excel exports into InovioHCM.

    python backend/scripts/import_xlsx.py <file.xlsx> [<file.xlsx> ...] [--dry-run]

The kind of each workbook is detected from its layout:

* Employee template (74 columns, ``EmployeeCode`` header) -> ``employees`` (upsert by employee code), the
  departments they use, and any missing name-only constants (grade, division, designation, ...).
* Leave Quota Report   -> ``leave_quotas``    (source ``leave-quota:<year>``)
* Leave Balance Report -> ``leave_balances``  (source ``leave-balance:<year>-<month>``)
* Work Schedule        -> ``work_schedules``  (source ``work-schedule:<year>-<month>``)

Re-running is safe: employees are updated in place, constants are only added when missing, and report-style
imports replace only the rows that carry the same ``source`` label. Nothing else is deleted.

The workbooks hold personal data. This script reads them in place, never copies them, and prints counts only.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy.orm import Session  # noqa: E402

from app.db.session import get_engine  # noqa: E402
from app.services.xlsx_import import HANDLERS, ORDER, import_employees, import_leave_balance, import_leave_quota, import_work_schedule, kind_of, read_rows  # noqa: E402,F401


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    paths = [Path(arg) for arg in argv if not arg.startswith("--")]
    if not paths:
        print(__doc__)
        return 2
    loaded = []
    for path in paths:
        if not path.exists():
            print(f"missing: {path.name}")
            return 1
        rows = read_rows(path)
        loaded.append((kind_of(rows), path, rows))
    loaded.sort(key=lambda item: ORDER.index(item[0]))

    with Session(get_engine()) as db:
        for kind, path, rows in loaded:
            summary = HANDLERS[kind](db, rows)
            db.flush()
            print(f"[{kind}] {path.name}")
            for label, value in summary.items():
                print(f"    {label}: {value}")
        if dry_run:
            db.rollback()
            print("dry run: nothing was saved")
        else:
            db.commit()
            print("saved")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

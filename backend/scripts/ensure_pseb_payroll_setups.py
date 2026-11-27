"""Add the PSEB payroll setups that FlowHCM keeps beside each company (idempotent).

    python backend/scripts/ensure_pseb_payroll_setups.py [--dry-run]

Each company that pays some people through PSEB has a second Payroll Setup named "PSEB <company>". A PSEB setup that has no saved settings yet gets a copy of its
company's settings (pay cycle, payslip options, logo ...), so it pays and prints like the company until someone changes it.
Running the script again changes nothing for setups that already exist and already have settings.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.db.session import open_session  # noqa: E402
from app.models import ListRecord, SettingValue  # noqa: E402
from app.services import audit  # noqa: E402

SETUPS = "catalog-payroll-setup"
# The PSEB twin of each company payroll setup (FlowHCM naming).
NEEDED = (
    "PSEB Apex Solutions",
    "PSEB Codified Digital Studios",
    "PSEB Ink Blaze",
    "PSEB Inoviotech Pvt Ltd",
    "PSEB JD Tech",
    "PSEB Orion Studios",
    "PSEB Vanguard Studios",
    "PSEB Zenium Ink",
)


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    db = open_session()
    known = {str((row.cells or [""])[0]).strip() for row in db.scalars(select(ListRecord).where(ListRecord.screen == SETUPS, ListRecord.is_deleted.is_(False)))}
    added = 0
    for name in NEEDED:
        if name in known:
            print(f"  {name}: already there")
            continue
        print(f"  {name}: {'would add' if dry_run else 'added'}")
        if not dry_run:
            db.add(ListRecord(screen=SETUPS, cells=[name], status="Active", created_by="System"))
            audit.record(db, None, "create", "payroll_setup", name, {"because": "PSEB payroll setup from FlowHCM company list"})
        added += 1
    copied = 0
    for name in NEEDED:
        company = name.removeprefix("PSEB ")
        mine = f"payroll-setup:{name}"
        if db.scalar(select(SettingValue.id).where(SettingValue.screen == mine).limit(1)) is not None:
            continue
        values = list(db.scalars(select(SettingValue).where(SettingValue.screen == f"payroll-setup:{company}")))
        if not values:
            print(f"  {name}: no settings to copy ({company} has none)")
            continue
        print(f"  {name}: {'would copy' if dry_run else 'copied'} {len(values)} settings of {company}")
        for value in values:
            db.add(SettingValue(screen=mine, field=value.field, value=value.value))
        audit.record(db, None, "create", "payroll_setup_settings", name, {"copied_from": company, "settings": len(values)})
        copied += 1
    print(f"{copied} setup(s) {'would get' if dry_run else 'got'} the settings of their company")
    if dry_run:
        db.rollback()
    else:
        db.commit()
    print(f"{'dry run: ' if dry_run else ''}{added} setup(s) {'would be added' if dry_run else 'added'}, {len(NEEDED) - added} already present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

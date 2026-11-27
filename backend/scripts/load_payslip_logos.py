"""Load the company logos that are printed on payslips.

    python backend/scripts/load_payslip_logos.py "<folder with one sub-folder per company, each with Name.png>" [--dry-run]

Every logo is matched to the payroll setups of that company by name ("The Apex Solutions" -> "Apex Solutions", "The Apex Solutions" and "PSEB Apex Solutions";
"Inoviotech Private Limited" -> "Inoviotech Pvt Ltd"; a one-letter slip in a file name still matches) and kept with the setup as its Payslip Logo
(`payroll-setup:<name>` / `payslipLogo`, the same value Payroll Setup > Pay Schedule > Payslip Logo saves). The PNG is used when there is one, else the JPEG.
A setup with no logo in the folder is left as it is, and a setup that already has the same logo is not touched, so running it again changes nothing.
"""

from __future__ import annotations

import base64
import difflib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.db.session import open_session  # noqa: E402
from app.models import ListRecord, SettingValue  # noqa: E402
from app.services import audit  # noqa: E402

SETUPS = "catalog-payroll-setup"
MAX_LOGO_CHARS = 250_000  # the limit the Payroll Setup screen puts on a logo
PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def key_of(name: str) -> str:
    """A company name reduced to what identifies it: no "The", no "PSEB" prefix, no "Private Limited" / "Pvt Ltd"."""
    text = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    text = re.sub(r"^(the|pseb)\s+", "", text.strip())
    text = re.sub(r"\s+(private limited|pvt ltd|pvt limited|pvt)$", "", text.strip())
    return " ".join(text.split())


def logos_in(folder: Path) -> dict[str, tuple[str, Path]]:
    """Company name -> (data URL, file): the picture inside each sub-folder, PNG before JPEG."""
    found: dict[str, tuple[str, Path]] = {}
    for sub in sorted(path for path in folder.iterdir() if path.is_dir()):
        pictures = sorted((p for p in sub.iterdir() if p.suffix.lower() in PICTURES), key=lambda p: (p.suffix.lower() != ".png", p.name))
        if not pictures:
            continue
        picture = pictures[0]
        url = f"data:{PICTURES[picture.suffix.lower()]};base64,{base64.b64encode(picture.read_bytes()).decode()}"
        found[picture.stem] = (url, picture)
    return found


def match(setup: str, logos: dict[str, tuple[str, Path]]) -> str | None:
    """The logo (by company name) of a payroll setup: the same name once the small words are gone, else the one name that is nearly the same."""
    wanted = key_of(setup)
    keys = {key_of(name): name for name in logos}
    if wanted in keys:
        return keys[wanted]
    close = difflib.get_close_matches(wanted, list(keys), n=1, cutoff=0.9)
    return keys[close[0]] if close else None


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    folders = [Path(arg) for arg in argv if not arg.startswith("--")]
    if len(folders) != 1 or not folders[0].is_dir():
        print(__doc__)
        return 2
    logos = logos_in(folders[0])
    print(f"{len(logos)} logo(s) in the folder: {', '.join(sorted(logos))}")
    db = open_session()
    setups = [str((row.cells or [""])[0]).strip() for row in db.scalars(select(ListRecord).where(ListRecord.screen == SETUPS, ListRecord.is_deleted.is_(False)))]
    changed = unchanged = 0
    used: set[str] = set()
    for setup in sorted(setups):
        name = match(setup, logos)
        if name is None:
            print(f"  {setup}: no logo in the folder")
            continue
        url, picture = logos[name]
        if len(url) > MAX_LOGO_CHARS:
            print(f"  {setup}: {picture.name} is too big ({len(url)} characters, the limit is {MAX_LOGO_CHARS})")
            continue
        used.add(name)
        row = db.scalar(select(SettingValue).where(SettingValue.screen == f"payroll-setup:{setup}", SettingValue.field == "payslipLogo"))
        if row is not None and row.value == url:
            unchanged += 1
            print(f"  {setup}: already has {picture.name}")
            continue
        print(f"  {setup}: {'would get' if dry_run else 'gets'} {picture.name} ({len(url)} characters){' (replaces another logo)' if row is not None and row.value else ''}")
        if not dry_run:
            if row is None:
                db.add(SettingValue(screen=f"payroll-setup:{setup}", field="payslipLogo", value=url))
            else:
                row.value = url
            audit.record(db, None, "update", f"setting:payroll-setup:{setup}", setup, {"fields": ["payslipLogo"], "because": f"logo loaded from {picture.name}"})
        changed += 1
    for name in sorted(set(logos) - used):
        print(f"  logo {name!r} matches no payroll setup")
    if dry_run:
        db.rollback()
    else:
        db.commit()
    print(f"{'dry run: ' if dry_run else ''}{changed} setup(s) {'would change' if dry_run else 'changed'}, {unchanged} already had the logo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

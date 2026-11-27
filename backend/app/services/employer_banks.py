"""Employer bank accounts: the company accounts that salaries are paid from (bank, branch, account number, account title).

They are kept once, in Organization > Constant > Bank Branch (`constant-bank-branch`: bank, city, branch name, branch no, account no, account title), and everything that shows an
employer's bank reads them from there: the Employer columns of the Payroll Summary, the Employer Bank of the salary reports, the sender account of the bank advice file.
The employer account of an employee is, in order: the one picked in Salary Setup (Branch, written "<branch> - <account title>"), the one whose account number the salary details
already hold (loaded from a FlowHCM workbook), the one that belongs to the employee's Processing Entity ("Orion" -> "The Orion Studios"). With none of them the details are used as they are.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ListRecord

SCREEN = "constant-bank-branch"
# the bank as FlowHCM prints it in a report, whichever way it was typed
SHORT = {"united bank limited": "UBL", "ubl": "UBL", "habib bank limited": "Habib Bank Limited", "habib bank": "Habib Bank Limited", "hbl": "Habib Bank Limited"}


@dataclass(frozen=True)
class Account:
    bank: str
    city: str
    branch: str
    branch_no: str
    number: str
    title: str

    @property
    def label(self) -> str:
        """What Salary Setup shows and keeps for the branch: the branch name alone does not say which company's account it is."""
        return f"{self.branch} - {self.title}" if self.title else self.branch


PROFILE_BANK = (("bank", "Bank"), ("accountNo", "AccountNo"), ("accountTitle", "AccountTitle"), ("branchCode", "BranchCode"))


def paid_to(employee: Any, details: dict | None) -> dict:
    """The salary details with the employee's own bank: Employee information > Bank Information comes first, the salary record fills what the profile leaves blank.
    When the profile names another bank than the salary record, the record's account, title and branch belong to that other bank and are not borrowed."""
    out = dict(details or {})
    profile = getattr(employee, "profile", None) or {}
    own = {key: str(profile.get(name) or "").strip() for key, name in PROFILE_BANK}
    if own["bank"] and out.get("bank") and short_bank(own["bank"]).lower() != short_bank(str(out["bank"])).lower():
        for key in ("accountNo", "accountTitle", "branchCode"):
            out.pop(key, None)
    out.update({key: value for key, value in own.items() if value})
    return out


def employee_bank(name: str) -> str:
    """An employee's bank as it is stored: Habib Bank is written in full, "Habib Bank Limited", however a file writes it; any other name is kept as typed."""
    full = short_bank(name)
    return full if full == "Habib Bank Limited" else str(name or "")


def short_bank(name: str) -> str:
    return SHORT.get(" ".join(str(name or "").lower().split()), str(name or "").strip())


def accounts(db: Session) -> list[Account]:
    """The active Bank Branch rows that have an account number."""
    out = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == SCREEN, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        if row.status == "Inactive":
            continue
        cells = [str(cell or "").strip() for cell in [*(row.cells or []), "", "", "", "", "", ""][:6]]
        if cells[4]:
            out.append(Account(bank=cells[0], city=cells[1], branch=cells[2], branch_no=cells[3], number=cells[4], title=cells[5]))
    return out


def _of_entity(found: list[Account], entity: str) -> Account | None:
    key = " ".join(entity.lower().split())
    if len(key) < 3:
        return None
    return next((a for a in found if key in a.title.lower() or key in a.branch.lower()), None)


def for_employee(found: list[Account], entity: str, details: dict[str, Any]) -> tuple[str, str, str, str]:
    """(bank, branch, account number, account title) of the employer that pays this employee; blanks when nothing says."""
    picked = str(details.get("branch") or "").strip().lower()
    number = str(details.get("employerAccountNo") or "").strip()
    chosen = next((a for a in found if picked and picked in (a.label.lower(), a.number, a.title.lower())), None)
    chosen = chosen or (next((a for a in found if number and a.number == number), None) if number else None) or _of_entity(found, entity)
    if chosen:
        return short_bank(chosen.bank), chosen.branch, chosen.number, chosen.title
    return (short_bank(str(details.get("employerBank") or "")), str(details.get("employerBranch") or "").strip(), number, str(details.get("employerTitle") or "").strip())


def bank_name(found: list[Account], entity: str, details: dict[str, Any]) -> str:
    """The Employer Bank of the salary reports: what the salary details say, else the bank of the employer account found for the employee."""
    raw = str(details.get("employerBank") or "").strip()
    return {"united bank limited": "UBL"}.get(raw.lower(), raw) or for_employee(found, entity, details)[0]  # Salary Setup keeps the constant's long name, the reports print it as FlowHCM does

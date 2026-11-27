"""The bank advice file of a month's salaries (UBL IBFT upload format): one line per employee paid by bank transfer."""

from __future__ import annotations

import calendar
import csv
import io
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, EmployeeSalary, ListRecord, Payslip
from app.services import payroll as engine
from app.services import safe_zip
from app.services.employer_banks import accounts as employer_accounts
from app.services.employer_banks import for_employee, paid_to
from app.services.entity import processing_entity

HEADER = ["Company Account No", "Customer Unique ID", "Remittance Type", "Sender Name", "Local Amount", "Beneficiary Name", "Beneficiary Account No", "Beneficiary Bank Code",
          "Beneficiary Bank Name", "Beneficiary Email ID", "Beneficiary Mobile Number", "Remarks", "UBP Consumer No", "UBP Company Code", "UBP Bill Nick"]
# Bank name as the bank's file wants it, and its code; the same-bank payments (FT) are those to the sender's own bank.
BANKS = {"ubl": ("UBL", "86"), "united bank limited": ("UBL", "86"), "habib bank": ("Habib Bank Limited", "54"), "hbl": ("Habib Bank Limited", "54"), "habib bank limited": ("Habib Bank Limited", "54")}
NOT_BY_BANK = ("chq", "cheque", "pseb", "cash")  # paid some other way (cheque, savings certificate, cash)
SENDER_BANK = "ubl"
BRANCH_SCREEN = "constant-bank-branch"


def label_of(group: str, label: str, year: int, month: int) -> str:
    """"Synexio Salary (Sep-26)": the label typed in, else the first word of the employee group."""
    name = label.strip() or (group.strip().split()[0] if group.strip() else "Payroll")
    return f"{name} Salary ({calendar.month_abbr[month]}-{str(year)[2:]})"


def bank_codes(db: Session) -> dict[str, tuple[str, str]]:
    """Bank key -> (the bank's name, its IBFT code) from Organization > Constant > Employee Bank, for the banks that have a code."""
    from app.services.report_import import bank_key

    found = {}
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == "constant-employee-bank", ListRecord.is_deleted.is_(False))):
        cells = [str(cell or "").strip() for cell in [*(row.cells or []), "", ""][:2]]
        if cells[0] and cells[1]:
            found[bank_key(cells[0])] = (cells[0], cells[1])
    return found


def _company(db: Session) -> tuple[str, str]:
    """The company's own account (sender): the account of the Bank Branch whose account title (or branch name, in older rows) carries the company's name, else the first one."""
    found = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == BRANCH_SCREEN, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        cells = [*(row.cells or []), "", "", "", "", "", ""]
        if cells[4]:
            owner = next((str(cell).strip() for cell in (cells[5], cells[2]) if "inoviotech" in str(cell).lower()), str(cells[5] or cells[2]).strip())
            found.append((str(cells[4]).strip(), owner))
    return next((item for item in found if "inoviotech" in item[1].lower()), found[0] if found else ("", ""))


# The sheets of Salary Advice > Format: the bank takes same-bank payments (FT) and other-bank payments (IBFT) as separate files, each numbered from 001; "IBFT & FT" shows both
# in one table (IBFT lines first, then FT, each numbered from 001 as in its own file).
BOTH = "IBFT & FT"
SHEET_FORMATS = {"IBFT Sheet Format": "IBFT", "FT Sheet Format": "FT", "IBFT & FT Sheet Format": BOTH}


def _sender_name(title: str) -> str:
    return "INOVIOTECH PRIVATE LIMITED" if "inoviotech" in title.lower() or not title else title.upper()


def build(db: Session, year: int, month: int, employees: list[Employee], group: str = "", label: str = "", entity: str = "", kind: str = "") -> tuple[list[dict[str, Any]], list[str]]:
    """(lines of the file, who was left out and why). Only approved, not held payslips with a bank account and a net salary are paid; `kind` ("FT" or "IBFT") keeps one sheet's payments; `BOTH` keeps both, IBFT lines first, each type numbered from 001."""
    company_account, company_name = _company(db)
    company_accounts = {item.number: item for item in employer_accounts(db)}  # the Bank Branch rows: the only accounts a line may be paid from
    groups = [item for item in group.split("|") if item and item != "--ALL--"]  # one or several Employee Groups
    remarks = label_of(groups[0] if len(groups) == 1 else "", label, year, month)
    wanted = [e for e in employees if not groups or e.employee_group in groups]
    slips = {s.employee_id: s for s in db.scalars(select(Payslip).where(Payslip.year == year, Payslip.month == month, Payslip.payslip_type == "Salary", Payslip.employee_id.in_([e.id for e in wanted] or [0])))}
    salaries = {s.employee_id: s for s in db.scalars(select(EmployeeSalary).where(EmployeeSalary.employee_id.in_([e.id for e in wanted] or [0])))}
    entities = {item.strip().lower() for item in entity.split("|") if item.strip()}
    if entities:  # the company that processes the payment (the Final Disbursement workbook's Processing Entity)
        wanted = [e for e in wanted if processing_entity(e, salaries.get(e.id)).lower() in entities]
    stamp = f"{date.today():%Y%m%d}"
    listed = bank_codes(db)
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []
    for employee in sorted(wanted, key=lambda e: e.name.lower()):
        who = f"({employee.code}) {employee.name}"
        slip = slips.get(employee.id)
        details = (salaries[employee.id].details or {}) if employee.id in salaries else {}
        own = paid_to(employee, details)  # the bank on the employee's profile decides the sheet
        bank, account = str(own.get("bank") or "").strip(), str(own.get("accountNo") or "").strip()
        if slip is None or slip.status not in engine.APPROVED:
            continue
        if slip.held or "hold" in bank.lower():
            skipped.append(f"{who}: salary on hold")
        elif slip.net <= 0:
            skipped.append(f"{who}: no net salary")
        elif not bank or not account or any(word in bank.lower() for word in NOT_BY_BANK) or account.lower() == bank.lower():
            skipped.append(f"{who}: not paid by bank transfer ({bank or 'no bank'})")
        else:
            from app.services.report_import import bank_key

            known = BANKS.get(re.sub(r"\s+", " ", bank.lower()))
            name, code = known if known else listed.get(bank_key(bank), (bank, ""))  # UBL and HBL as the bank file writes them, any other bank by its listed code
            if known and known[0] == "UBL" and account.isdigit() and len(account) == 13:
                account = account[4:]  # a UBL account is written branch code + account number; the file takes the account number
            # paid from the employee's own company account (Salary Setup's Branch / account, else the Processing Entity's), the one the salary reports print; else Inoviotech's
            own_account = for_employee(list(company_accounts.values()), processing_entity(employee, salaries.get(employee.id)), details)[2]
            payer = company_accounts.get(own_account)
            rows.append({"company_account": payer.number if payer else company_account, "sender": _sender_name(payer.title if payer else company_name), "code": employee.code, "name": employee.name.strip(), "account": account, "bank": name, "bank_code": code, "amount": str(slip.net.quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
                         "type": "FT" if known and known[0].lower() == SENDER_BANK else "IBFT"})
    if kind == BOTH:
        rows = [row for type_ in ("IBFT", "FT") for row in rows if row["type"] == type_]
    else:
        rows = [row for row in rows if not kind or row["type"] == kind]
    counts: dict[str, int] = {}
    for number, row in enumerate(rows, start=1):
        if kind == BOTH:
            counts[row["type"]] = number = counts.get(row["type"], 0) + 1
        row.update(unique_id=f"{stamp}-Payroll-{number:03d}", remarks=remarks)
    return rows, skipped


def sheet_row(row: dict[str, Any]) -> list[str]:
    """One line of the file, in the order of HEADER."""
    return [row["company_account"], row["unique_id"], row["type"], row["sender"], row["amount"], row["name"], row["account"], row["bank_code"], row["bank"], "", "", row["remarks"], "", "", ""]


def to_csv(rows: list[dict[str, Any]]) -> bytes:
    return table_csv(HEADER, [sheet_row(row) for row in rows])


def table_csv(columns: list[str], rows: list[list[str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(columns)
    writer.writerows(safe_zip.csv_row(row) for row in rows)  # a name or remark starting with = + - @ must not open as a formula at the bank or in Finance
    return buffer.getvalue().encode("utf-8-sig")

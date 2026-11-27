"""The Employee Payslip Detail sheet: one Excel row per employee for a payroll month, in the layout FlowHCM exported (PayrollFTMO<Mon><YY>-<Company>.xlsx).

Left to right: who (code, name, station, group, department, designation, date of joining), the payslip (period, payroll start and end, payroll setup), the attendance counts of the
cycle, the earnings (Basic Salary first, then every other allowance or addition that any of the payslips has, one column per title), Total Earnings, the
deductions (one column per title, income tax among them), Total Deductions and TotalSalary (the net). The columns after the attendance depend on the payslips in
the file, because every company names its allowances and deductions differently. Attendance counts come from what was stored with the payslip when payroll ran;
a payslip made before they were stored is worked out again from the attendance of its cycle.

Every Car Allowance line is added into one CarAllowance column: the plain Car Allowance, Car Allowance Standard, Car Allowance Difference, Car Allowance Arrears Standard and
Car Allowance Arrears Difference (an Allowance request whose Title only says "Allowance" but whose Allowance Type is Car Allowance too; see `payroll.allowance_label`).
The same for the Transportation Allowance (also written Transport Allowance): one TransportationAllowance column. The separate lines stay on the payslip itself.

Total Earnings is the gross salary plus the additions (bonus, overtime, ...), Total Deductions the deductions plus income tax, so TotalSalary = Total Earnings - Total
Deductions, which is the net of the payslip.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, Payslip, SettingValue
from app.services import attendance as att
from app.services import leave as leave_service
from app.services import payroll as engine
from app.services import safe_zip

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
DEFAULT_COMPANY = "Inoviotech Pvt Ltd"
WHO = ["Employee Code", "Employee Name", "StationName", "EmployeeGroup", "DepartmentName", "DesignationName", "DateOfJoining", "PayslipPeriod", "PayrollStartDate", "PayrollEndDate", "PayrollSetupName"]
ATTENDANCE = ["TotalPresent", "TotalAbsent", "TotalLeave", "TotalLeaveWithoutPay", "TotalSandwichDays", "ExemptedAbsentDays", "PresentOnHoliday", "OffDays", "GazzettedHoliday", "SpecialHoliday"]
WIDTHS = [16, 32, 14, 17, 32, 44, 15, 15, 17, 16, 20]
# "Bonus: Eid" and "Loan: Car" are the Bonus and Loan columns; an allowance or deduction is named by its title.
PREFIXES = {"bonus", "commission", "reimbursement", "loan", "advance salary"}
TITLED = {"allowance", "deduction"}


def company(db: Session, setup: str = "") -> str:
    if setup.strip():
        return setup.strip()
    saved = db.scalar(select(SettingValue.value).where(SettingValue.screen == "org-company", SettingValue.field == "companyName"))
    return str(saved).strip() if saved and str(saved).strip() else DEFAULT_COMPANY


def file_name(db: Session, year: int, month: int, setup: str = "", group: str = "") -> str:
    """PayrollFTMO<Mon><YY>-<Company>.xlsx; with an Employee Group chosen the group takes the company's place (PayrollFTMOOct26-ZeniumInk.xlsx)."""
    name = re.sub(r"[^A-Za-z0-9]+", "", group) or re.sub(r"[^A-Za-z0-9]+", "", company(db, setup)) or "Company"
    return f"PayrollFTMO{MONTHS[month - 1][:3]}{str(year)[2:]}-{name}.xlsx"


def sheet_title(group: str = "") -> str:
    """The tab of the workbook: the Employee Group chosen (Excel allows 31 characters and none of : / ? * [ ] or a backslash), else Employee Payslip Detail."""
    clean = re.sub(r"[:\\/?*\[\]]", " ", group or "").strip()[:31].strip()
    return clean or "Employee Payslip Detail"


def column_name(label: str) -> str:
    """The sheet column a payslip line belongs to: the line's title without its detail in brackets, joined like FlowHCM's (CarAllowance, PreJoiningDateDeduction)."""
    text = re.sub(r"\s*\(.*?\)", "", str(label)).strip()
    head, _, tail = text.partition(":")
    if tail.strip():
        text = tail.strip() if head.strip().lower() in TITLED else head.strip() if head.strip().lower() in PREFIXES else text
    return re.sub(r"[^A-Za-z0-9]+", "", text.title() if text.islower() else text) or "Other"


CAR_COLUMN = "CarAllowance"
TRANSPORT_COLUMN = "TransportationAllowance"
SALARY_ARREARS_COLUMN = "SalaryArrears"  # Allowance Type "Salary Arrears" (and the old "Other Arrears")
NON_SALARY_ARREARS_COLUMN = "NonSalaryArrears"  # Allowance Type "Non Salary Arrears"
FIXED_EARNINGS = ["BasicSalary", SALARY_ARREARS_COLUMN, NON_SALARY_ARREARS_COLUMN, TRANSPORT_COLUMN, CAR_COLUMN]


def _names(label: str, *words: str) -> bool:
    """True when the payslip line says one of `words` as a word of its own ("Car Standard", "Transport Arrears Difference"), so a line that leaves "Allowance" out still goes to its column,
    whatever Allowance Type (Non Salary Arrears, Others ...) it was filed under."""
    return any(word in re.split(r"[^a-z0-9]+", str(label).lower()) for word in words)


def earning_column(label: str, kind: str = "") -> str:
    """The sheet column of an earning: its title's column, except that every line that says Car Allowance, and every line that says Transportation Allowance (Transport Allowance too),
    whatever else it says (Standard, Difference, Arrears Standard, Arrears Difference ...), is added into the one CarAllowance / TransportationAllowance column.

    An Allowance request (`kind` is its Allowance Type, "Other" when it has none) is filed by its type and never by its Title, so what HR writes as a title or description makes no column of its
    own: House Allowance, Medical, Salary Arrears (SalaryArrears), Non Salary Arrears (NonSalaryArrears); the old Other Arrears goes to SalaryArrears ... one column each, no type = OtherAllowance."""
    if engine.says_car_allowance(label) or engine.says_car_allowance(kind) or _names(label, "car"):
        return CAR_COLUMN
    if engine.says_transport_allowance(label) or engine.says_transport_allowance(kind) or _names(label, "transport", "transportation"):
        return TRANSPORT_COLUMN
    if re.sub(r"[^a-z]", "", label.lower()) == "otherarrears" and not kind:
        return SALARY_ARREARS_COLUMN
    if kind:
        if kind.strip().lower() == "other arrears":  # the type of the days before Salary Arrears / Non Salary Arrears were told apart
            return SALARY_ARREARS_COLUMN
        return "OtherAllowance" if kind == "Other" else column_name(kind)
    return column_name(label)


# The deduction columns every sheet has, in this order (then the other deduction titles). A line is filed by its Deduction Type when the request has one, else by its words:
# LWP (LWP Deduction, LWOP), WFH 30% (Work From Home), Car Dep (also E-Challan), Loan, Advance (Advance Salary), IncomeTax (also the payslip's tax).
DEDUCTION_COLUMNS = ["LWP", "WFH30%", "CarDep", "Loan", "Advance", "IncomeTax"]


def _deduction_group(text: str) -> str:
    squashed = re.sub(r"[^a-z0-9]", "", str(text or "").lower())
    tail = re.sub(r"[^a-z0-9]", "", str(text or "").partition(":")[2].lower()) or squashed
    if "challan" in squashed or "cardep" in squashed:
        return "CarDep"
    if "workfromhome" in squashed or "wfh" in squashed:
        return "WFH30%"
    if "lwp" in squashed or "lwop" in squashed:
        return "LWP"
    if "advancesalary" in squashed:
        return "Advance"
    if squashed.startswith("loan"):
        return "Loan"
    if "incometax" in squashed or tail in ("tax", "extratax"):
        return "IncomeTax"
    return ""


def deduction_column(label: str, kind: str = "") -> str:
    """The sheet column of a deduction line: one of DEDUCTION_COLUMNS by its Deduction Type, else by what the line says (E-Challan is under CarDep), else its title's own column."""
    typed = kind not in ("", "Other")
    return _deduction_group(kind) or _deduction_group(label) or (column_name(kind) if typed else "OtherDeduction" if kind else column_name(label))


def _num(value: Any) -> int | float:
    amount = Decimal(str(value or 0))
    return int(amount) if amount == amount.to_integral_value() else float(amount)


def _day(value: date) -> str:
    return f"{value.year}-{value.month}-{value.day}"


def _counts(db: Session, slips: list[Payslip], employees: dict[int, Employee]) -> dict[int, dict[str, Any]]:
    """Attendance counts and cycle dates per payslip: stored with the payslip, or worked out again for one that was made before they were stored."""
    out: dict[int, dict[str, Any]] = {}
    for slip in slips:
        first, last = att.period_of(att.cycle_start_day(db, slip.payroll_setup), slip.year, slip.month)
        stored = (slip.lines or {}).get("attendance") or {}
        if "present" not in stored:
            summary = att.close_summary(db, [employees[slip.employee_id]], slip.year, slip.month, date.today(), first, last)[0]
            stored = {**stored, "present": summary.present, "absent": summary.absent, "leave": str(summary.lwp), "lwop": str(summary.lwop), "sandwich": summary.sandwich,
                      "on_holiday": summary.on_holiday, "off_days": summary.holidays, "gazetted": summary.gazetted, "special": summary.special}
        out[slip.id] = {"first": first, "last": last, **stored}
    return out


def build(db: Session, slips: list[Payslip], employees: dict[int, Employee], year: int, month: int, setup: str = "", group: str = "") -> bytes:
    """The workbook (as bytes) for these payslips."""
    counts = _counts(db, slips, employees)
    earning_columns: list[str] = []
    deduction_columns: list[str] = []
    rows: list[tuple[Payslip, dict[str, Decimal], dict[str, Decimal]]] = []
    for slip in slips:
        lines = slip.lines or {}
        earned: dict[str, Decimal] = {}
        add_kinds = lines.get("addition_kinds") or []
        for label, amount, kind in [*((l, a, "") for l, a in lines.get("earnings") or []), *((l, a, add_kinds[at] if at < len(add_kinds) else "") for at, (l, a) in enumerate(lines.get("additions") or []))]:
            earned[earning_column(label, kind)] = earned.get(earning_column(label, kind), Decimal(0)) + Decimal(str(amount))
        cut: dict[str, Decimal] = {}
        kinds = lines.get("deduction_kinds") or []
        for at, (label, amount) in enumerate(lines.get("deductions") or []):
            name = deduction_column(label, kinds[at] if at < len(kinds) else "")
            cut[name] = cut.get(name, Decimal(0)) + Decimal(str(amount))
        if slip.tax:
            cut["IncomeTax"] = cut.get("IncomeTax", Decimal(0)) + slip.tax
        for name in earned:
            if name not in earning_columns:
                earning_columns.append(name)
        for name in cut:
            if name not in deduction_columns:
                deduction_columns.append(name)
        rows.append((slip, earned, cut))
    deduction_columns[:] = [*DEDUCTION_COLUMNS, *[name for name in deduction_columns if name not in DEDUCTION_COLUMNS]]
    earning_columns[:] = [name for name in earning_columns if name != "BasicSalary"]
    # BasicSalary, the two arrears columns, TransportationAllowance and CarAllowance are always there (0 when a person has none), then the other earnings.
    earning_columns[:] = [name for name in earning_columns if name not in FIXED_EARNINGS]
    earning_columns[0:0] = FIXED_EARNINGS

    headers = [*WHO, *ATTENDANCE, *earning_columns, "Total Earnings", *deduction_columns, "Total Deductions", "TotalSalary"]
    sheet_book = openpyxl.Workbook()
    sheet = sheet_book.active
    sheet.title = sheet_title(group)
    centre = Alignment(horizontal="center")
    for row, text in enumerate((group.strip() or company(db, setup), "Employee Payslip Detail", f"Payslip for the Month of {MONTHS[month - 1]} {year}"), start=1):
        sheet.cell(row, 3, text).alignment = centre
        sheet.merge_cells(start_row=row, start_column=3, end_row=row, end_column=12)
    medium = Side(style="medium")
    frame = Border(left=medium, right=medium, top=medium, bottom=medium)
    other_first = len(WHO)  # "Other" covers PayrollSetupName and the attendance counts
    earn_first = len(WHO) + len(ATTENDANCE) + 1
    cut_first = earn_first + len(earning_columns) + 1
    for label, first, last in (("Other", other_first, len(WHO) + len(ATTENDANCE)), ("Allowances", earn_first, earn_first + len(earning_columns) - 1),
                               ("Deductions", cut_first, cut_first + max(len(deduction_columns), 1) - 1)):
        if label == "Deductions" and not deduction_columns:
            continue  # nothing to head
        sheet.cell(6, first, label).alignment = centre
        if last > first:
            sheet.merge_cells(start_row=6, start_column=first, end_row=6, end_column=last)
        for column in range(first, last + 1):
            sheet.cell(6, column).border = frame
    for column, text in enumerate(headers, start=1):
        sheet.cell(7, column, text)
        sheet.column_dimensions[get_column_letter(column)].width = WIDTHS[column - 1] if column <= len(WIDTHS) else max(12, len(text) + 3)

    for at, (slip, earned, cut) in enumerate(rows, start=8):
        employee, count = engine.as_paid(slip, employees[slip.employee_id]), counts[slip.id]
        gross_total = slip.gross + slip.additions
        cut_total = slip.deductions + slip.tax
        values: list[Any] = [
            employee.code, employee.name, employee.station, employee.employee_group, employee.department.name if employee.department else "", employee.designation,
            _day(joined) if (joined := leave_service.parse_day(employee.joining_date)) else "", slip.payslip_period, _day(count["first"]), _day(count["last"]), slip.payroll_setup,
            _num(count.get("present")), _num(count.get("absent")), _num(count.get("leave")), _num(count.get("lwop")), _num(count.get("sandwich")), 0,
            _num(count.get("on_holiday")), _num(count.get("off_days")), _num(count.get("gazetted")), _num(count.get("special")),
            *[_num(earned.get(name)) for name in earning_columns], _num(gross_total),
            *[_num(cut.get(name)) for name in deduction_columns], _num(cut_total), _num(slip.net),
        ]
        for column, value in enumerate(values, start=1):
            sheet.cell(at, column, value)
    safe_zip.no_formulas(sheet)
    buffer = BytesIO()
    sheet_book.save(buffer)
    return buffer.getvalue()

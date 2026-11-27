"""Employee separation: exit request -> clearance -> exit interview -> final settlement -> inactivation.

An exit request (``req:employee-exit``) is approved on submission (the reference has no approval step for it). That
creates, as ``req:clearance`` rows routed through the chosen Clearance Template, one clearance request per exit with
"Clearance" = Yes, and a ``req:exit-interview`` row with "Exit Interview" = Yes. The exit row keeps the state of each step
(``clearance``, ``interview``, ``settlement``) so its list can show them. Final Settlement is a payslip of type "FnF"
(see ``app/services/payroll.py``); once that payslip is approved the employee is made Inactive when the exit says so.
"""

from __future__ import annotations

import calendar
import json
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, EmployeeSalary, ListRecord, Payslip, SettingValue, User
from app.services import leave as leave_service
from app.services import attendance as att
from app.services import payroll as engine

EXIT = "req:employee-exit"
CLEARANCE = "req:clearance"
INTERVIEW = "req:exit-interview"
TEMPLATE_SCREEN = "catalog-clearance-template"
GENERAL = "separation-general"
AUTO_SCREENS = {"employee-exit"}


def _stamp() -> str:
    from datetime import datetime

    return datetime.now().strftime("%d-%b-%Y %I:%M %p")


def _yes(value: Any) -> bool:
    return str(value or "").strip().lower() == "yes"


def template_chain(db: Session, name: str) -> dict[str, Any] | None:
    """The approval chain of a Clearance Template (cells: name, chain JSON)."""
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == TEMPLATE_SCREEN, ListRecord.is_deleted.is_(False))):
        cells = row.cells if isinstance(row.cells, list) else []
        if cells and str(cells[0]) == name and len(cells) > 1:
            try:
                chain = json.loads(str(cells[1]))
            except ValueError:
                return None
            return chain if isinstance(chain, dict) and chain.get("mode") == "multi" else None
    return None


def parallel_clearance(db: Session) -> bool:
    row = db.scalar(select(SettingValue).where(SettingValue.screen == GENERAL, SettingValue.field == "clearanceSameTime"))
    return bool(row and row.value == "ON")


def _linked(data: dict[str, Any], exit_id: int, extra: dict[str, Any]) -> dict[str, Any]:
    """A system-created request tied to an exit. `requesterId` 0 keeps it away from the exiting employee."""
    return {
        "employeeId": data.get("employeeId"), "employee": data.get("employee"), "code": data.get("code"), "snap": data.get("snap"),
        "requesterId": 0, "addedBy": "System", "addedOn": _stamp(), "status": "Pending", "approvals": [], "level": 0, "route": [],
        "values": {"ExitId": str(exit_id), "ExitType": (data.get("values") or {}).get("ExitType", ""), "LeavingDate": (data.get("values") or {}).get("LeavingDate", "")},
        **extra,
    }


def on_exit_created(db: Session, exit_row: ListRecord, route_builder) -> None:
    """Create the clearance and exit interview requests of a new exit."""
    data = dict(exit_row.cells[0])
    values = data.get("values") or {}
    state: dict[str, Any] = {"clearance": "Not Required", "interview": "Not Required", "settlement": "Not Run"}
    if _yes(values.get("IsClearance")):
        template = str(values.get("ClearanceTemplate") or "")
        chain = template_chain(db, template)
        requester = db.get(Employee, int(data["employeeId"])) if str(data.get("employeeId") or "").isdigit() else None
        route = route_builder(db, chain, requester) if chain else []
        row_data = _linked(data, exit_row.id, {"route": route, "parallel": parallel_clearance(db), "template": template})
        if not route:
            row_data["noRoute"] = True
        db.add(ListRecord(screen=CLEARANCE, cells=[row_data], status="Pending", created_by="System"))
        state["clearance"] = "Pending"
    if _yes(values.get("ExitInterview")):
        db.add(ListRecord(screen=INTERVIEW, cells=[_linked(data, exit_row.id, {"answers": [], "template": ""})], status="Pending", created_by="System"))
        state["interview"] = "Pending"
    data.update(state)
    exit_row.cells = [data]


def inactivate_for_exit(db: Session, exit_row: ListRecord) -> list[dict[str, str]]:
    """An approved exit makes the employee Inactive at once (owner's rule, 7 Nov 2026), not only when the settlement is approved.

    The status they had is kept on the exit (`prevStatus`) so that taking the exit back restores it. The Final Settlement still finds them: while an exit is open they are in
    Employee Separation (OrgFilter with `exits`). Returns the status change for the audit trail (empty when nothing changed)."""
    data = dict(exit_row.cells[0]) if exit_row.cells and isinstance(exit_row.cells[0], dict) else {}
    employee = db.get(Employee, int(data["employeeId"])) if str(data.get("employeeId") or "").isdigit() else None
    if employee is None or exit_row.status not in engine.APPROVED or employee.account_status == "Inactive":
        return []
    data["prevStatus"] = employee.account_status
    exit_row.cells = [data]
    employee.account_status = "Inactive"
    return [{"type": "Change in Status", "from": data["prevStatus"], "to": "Inactive"}]


def reactivate_for_deleted_exit(db: Session, exit_row: ListRecord) -> list[dict[str, str]]:
    """Deleting an exit from Employee Separation makes the employee Active again (owner's rule), unless another exit of theirs is still open.

    An exit can only be deleted before its settlement is run, so the person is still an employee; whatever status they had when it was filed (`prevStatus`, empty when they were
    already Inactive then) does not keep them Inactive."""
    data = exit_row.cells[0] if exit_row.cells and isinstance(exit_row.cells[0], dict) else {}
    previous = "Active"
    employee = db.get(Employee, int(data["employeeId"])) if str(data.get("employeeId") or "").isdigit() else None
    if employee is None or employee.account_status != "Inactive":
        return []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == EXIT, ListRecord.is_deleted.is_(False), ListRecord.status.in_(OPEN_STATES), ListRecord.id != exit_row.id)):
        other = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if str(other.get("employeeId")) == str(employee.id) and other.get("settlement") != "Done":
            return []
    employee.account_status = previous
    return [{"type": "Change in Status", "from": "Inactive", "to": previous}]


def update_exit(db: Session, exit_id: str | int, **changes: Any) -> None:
    row = db.get(ListRecord, int(exit_id)) if str(exit_id).isdigit() else None
    if row and row.screen == EXIT and row.cells and isinstance(row.cells[0], dict):
        data = dict(row.cells[0])
        data.update(changes)
        row.cells = [data]


OPEN_STATES = ("Pending", "Approved", "Forcefully Approved")


def check_new_exit(db: Session, screen: str, data: dict[str, Any]) -> None:
    """One exit at a time per employee: a second request is refused while the first is still open (not rejected, cancelled, deleted or settled)."""
    if screen != "employee-exit" or data.get("employeeId") in (None, ""):
        return
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == EXIT, ListRecord.is_deleted.is_(False), ListRecord.status.in_(OPEN_STATES))):
        other = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if str(other.get("employeeId")) == str(data.get("employeeId")) and other.get("settlement") != "Done":
            raise ValueError(f"An exit request for {other.get('employee') or 'this employee'} is already open (filed {other.get('addedOn') or 'earlier'} by {other.get('addedBy') or 'someone'}). Delete it first if it was filed by mistake.")


def can_delete_exit(data: dict[str, Any]) -> bool:
    """An exit can be taken back until its final settlement has been run."""
    return data.get("settlement") not in ("Run", "Done")


def linked_rows(db: Session, exit_id: int) -> list[ListRecord]:
    """The clearance and exit interview requests the system raised for an exit."""
    found = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen.in_((CLEARANCE, INTERVIEW)), ListRecord.is_deleted.is_(False))):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if str((data.get("values") or {}).get("ExitId")) == str(exit_id):
            found.append(row)
    return found


def on_decision(db: Session, screen: str, data: dict[str, Any], outcome: str) -> None:
    """Keep the exit row in step with its clearance."""
    if screen == "clearance":
        exit_id = (data.get("values") or {}).get("ExitId")
        update_exit(db, exit_id, clearance=outcome if outcome != "Forcefully Approved" else "Approved")


# ---- Final Settlement -----------------------------------------------------------------------------------------------


def open_exit_ids(db: Session) -> set[int]:
    """Employee ids with an exit that is not yet Done (Process Payroll > Move To FnF)."""
    found: set[int] = set()
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == EXIT, ListRecord.is_deleted.is_(False), ListRecord.status.in_(OPEN_STATES))):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        if data.get("settlement") == "Done":
            continue
        raw = data.get("employeeId")
        if str(raw or "").isdigit():
            found.add(int(raw))
    return found


def exits_ready(db: Session, employees: list[Employee]) -> list[tuple[ListRecord, dict[str, Any], Employee]]:
    """Approved exits whose clearance (when required) is complete and that have no settlement yet."""
    by_id = {str(e.id): e for e in employees}
    ready = []
    for row in db.scalars(select(ListRecord).where(ListRecord.screen == EXIT, ListRecord.is_deleted.is_(False)).order_by(ListRecord.id)):
        data = row.cells[0] if row.cells and isinstance(row.cells[0], dict) else {}
        employee = by_id.get(str(data.get("employeeId")))
        if not employee or row.status not in engine.APPROVED or data.get("settlement") in ("Run", "Done"):
            continue
        if data.get("clearance") in ("Pending", "Rejected", "Cancelled"):
            continue
        ready.append((row, dict(data), employee))
    return ready


NOTICE_DAYS = 30  # company rule: one month's notice for everybody; one salary is deducted when it is not served


def notice_shortfall(data: dict[str, Any], leaving: date, monthly_gross: Decimal) -> list[str] | None:
    """["Notice period not served", amount] when the notice has to be paid for, else None.

    An exit with a glossary reason follows it (see separation_policy); otherwise a resignation that leaves earlier than the notice period pays."""
    policy = data.get("policy")
    if policy:
        if not policy.get("noticeDeduction"):
            return None
        label = "Notice period not served" if policy.get("category") == "Voluntary" else f"Notice period deduction ({policy.get('reason')})"
        return [label, str(engine.r2(monthly_gross))]
    values = data.get("values") or {}
    if str(values.get("ExitType") or "Resignation") != "Resignation":
        return None
    resigned = leave_service.parse_day(values.get("ResignationDate"))  # only judged when the notice date was recorded
    if resigned is None:
        return None
    served = (leaving - resigned).days
    if served >= NOTICE_DAYS:
        return None
    return [f"Notice period not served ({max(served, 0)} of {NOTICE_DAYS} days)", str(engine.r2(monthly_gross))]


def settle(db: Session, exit_row: ListRecord, employee: Employee, by: str) -> Payslip:
    """The final settlement payslip: pro-rated salary to the leaving date plus that month's additions less deductions,
    plus the gratuity balance when the payroll setup has the gratuity policy on."""
    data = dict(exit_row.cells[0])
    leaving = leave_service.parse_day((data.get("values") or {}).get("LeavingDate")) or date.today()
    salary = db.scalar(select(EmployeeSalary).where(EmployeeSalary.employee_id == employee.id))
    if salary is None:
        raise ValueError(f"({employee.code}) {employee.name}: no salary setup")
    # The pay cycle the leaving date falls in (26th to 25th when the company pays that way) and how much of it was worked.
    start_day = att.cycle_start_day(db, salary.payroll_setup)
    year, month = leaving.year, leaving.month
    if start_day > 1 and leaving.day >= start_day:
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    cycle_first, cycle_last = att.period_of(start_day, year, month)
    slip = engine.calculate(db, employee, salary, year, month)
    # A month is 30 days (a day's pay is a thirtieth of the salary): leaving on or after the last day of the cycle is a full month, otherwise the days worked, at most 30.
    cycle_days = (cycle_last - cycle_first).days + 1
    elapsed = min((leaving - cycle_first).days + 1, cycle_days)
    total_days = att.PAY_DAYS
    worked_days = total_days if elapsed >= cycle_days else max(1, min(elapsed, total_days))
    share = Decimal(worked_days) / Decimal(total_days)
    gross = engine.r2(slip.gross * share)
    tax = engine.r2(slip.tax * share)
    earnings = [[label, str(engine.r2(engine.money(amount) * share))] for label, amount in slip.earnings]
    additions = list(slip.additions)
    config = engine.settings(db, salary.payroll_setup)
    gratuity = Decimal(0)
    joined = leave_service.parse_day(employee.joining_date)
    if config.get("gratuityEnabled") == "Yes" and joined:
        basic = slip.gross if config.get("gratuityBase") == "Gross salary" else slip.gross * engine.money(config.get("basicPercent") or 100) / 100  # "Gratuity Calculation Method"
        months = max(0, (leaving.year - joined.year) * 12 + leaving.month - joined.month - int(engine.money(config.get("gratuityAfterMonths"))))
        gratuity = engine.r2(basic * engine.money(config.get("gratuityPercent") or 100) / 100 * Decimal(months) / 12)
        if gratuity:
            additions.append(["Gratuity", str(gratuity)])
    total_additions = sum((engine.money(amount) for _, amount in additions), Decimal(0))
    deduction_lines, employer_lines = list(slip.deductions), list(slip.employer)
    if config.get("fnfPF") == "No":  # Payroll Setup > Final Settlement > "Include Pf Deduction Of FnF Month?": the provident fund is left out of the settlement
        deduction_lines = [line for line in deduction_lines if not str(line[0]).endswith("(Employee Share)")]
        employer_lines = [line for line in employer_lines if not str(line[0]).endswith("(Employer Share)")]
    shortfall = notice_shortfall(data, leaving, slip.gross)
    if shortfall:
        deduction_lines.append(shortfall)
    deductions = sum((engine.money(amount) for _, amount in deduction_lines), Decimal(0))
    net = engine.r2(gross + total_additions - deductions - tax)

    row = db.scalar(select(Payslip).where(Payslip.employee_id == employee.id, Payslip.year == year, Payslip.month == month, Payslip.payslip_type == "FnF"))
    if row is None:
        row = Payslip(employee_id=employee.id, year=year, month=month, payslip_type="FnF")
        db.add(row)
    auto = engine.chain_mode(db, "final-settlement") == "auto"
    row.payroll_setup, row.payslip_period = salary.payroll_setup, "Monthly Payslip"
    row.gross, row.additions, row.deductions, row.tax, row.net = gross, engine.r2(total_additions), engine.r2(deductions), tax, net
    row.lines = {
        "earnings": earnings, "additions": additions, "deductions": deduction_lines, "employer": employer_lines, "loans": slip.loans, "attendance": slip.attendance,
        "exitId": exit_row.id, "leavingDate": str(leaving), "proRata": f"{worked_days}/{total_days}", "inactivate": data.get("values", {}).get("InactivateAfterFnf", "Yes"),
        "restrictLogin": data.get("values", {}).get("RestrictUserOnLogin", "No"), "rehire": data.get("values", {}).get("RehireEligible", "Yes"),
        "rehireAfter": (data.get("policy") or {}).get("rehireAfter", ""), "separationReason": (data.get("policy") or {}).get("reason", data.get("values", {}).get("ResignReason", "")),
        "blacklist": bool((data.get("policy") or {}).get("blacklist")),
    }
    if slip.legacy_loan:
        row.lines["legacy_loan"] = slip.legacy_loan
    row.held, row.disbursed, row.created_by = False, False, by
    row.status = "Approved" if auto else "Pending"
    row.approvals = [{"by": "Auto Approved", "status": "Approved"}] if auto else []
    data["settlement"] = "Run"
    exit_row.cells = [data]
    if row.status in engine.APPROVED:
        on_fnf_approved(db, row)
    return row


def _disable_logins(db: Session, employee: Employee) -> None:
    for user in db.scalars(select(User).where(User.employee_id == employee.id)):
        if user.role != "super_admin":  # never lock out the last way into the system
            user.is_active = False


def _should_inactivate(lines: dict[str, Any]) -> bool:
    """The exit form defaults to Yes; empty or missing still inactivates. Any other Yes/yes/YES counts."""
    value = lines.get("inactivate", "Yes")
    if value in (None, ""):
        return True
    return _yes(value)


def finish_exit(db: Session, slip: Payslip) -> None:
    """Employee-side effects of a completed FnF: rehire memory, Inactive, login lockout. Safe to call twice."""
    if slip.payslip_type != "FnF":
        return
    lines = slip.lines or {}
    employee = db.get(Employee, slip.employee_id)
    if employee is None:
        return
    employee.profile = {**(employee.profile or {}), "_rehire": {"eligible": str(lines.get("rehire", "Yes")), "left": str(lines.get("leavingDate", "")), "after": str(lines.get("rehireAfter", "")),
                                                              "reason": str(lines.get("separationReason", ""))}}
    if lines.get("blacklist"):
        employee.profile = {**employee.profile, "_watch": "Blacklist"}
    if _should_inactivate(lines):
        employee.account_status = "Inactive"
        _disable_logins(db, employee)
    elif _yes(lines.get("restrictLogin")):
        _disable_logins(db, employee)


def on_fnf_approved(db: Session, slip: Payslip) -> None:
    """Approving the FnF (including Auto Approved on save) inactivates when the exit asks for it.

    Disbursement is the bank step; the Employee List Active column is account_status, which must change as soon as
    the settlement is approved, or the person still shows as Active after the process is completed.
    """
    if slip.payslip_type != "FnF" or slip.status not in engine.APPROVED:
        return
    finish_exit(db, slip)


def after_disburse(db: Session, slip: Payslip) -> None:
    """A disbursed FnF payslip marks the exit Done and reapplies inactivation (idempotent if already approved)."""
    if slip.payslip_type != "FnF":
        return
    update_exit(db, (slip.lines or {}).get("exitId", ""), settlement="Done")
    finish_exit(db, slip)

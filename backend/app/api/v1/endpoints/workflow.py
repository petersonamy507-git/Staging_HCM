from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, require
from app.core.permissions import SYSTEM_DEVELOPER
from app.db.session import get_db
from app.models import AttendanceRequest, AuditLog, Employee, LeaveRequest, ListRecord, SettingValue, User
from app.schemas.common import Page
from app.schemas.hr import (
    RecordBulkIn,
    AttendanceRequestIn,
    AttendanceRequestOut,
    AuditOut,
    Decision,
    LeaveRequestIn,
    LeaveRequestOut,
    RecordIn,
    RecordOut,
    SettingsPayload,
)
from app.services import access, audit, scope

router = APIRouter(tags=["workflow"])


def _own_or_manager(actor: User, employee_id: int, permission: str) -> None:
    """Employees may only act on their own record; roles with the approve permission may act on anyone's."""
    if access.allows(actor, f"approve:{permission}"):
        return
    if actor.employee_id != employee_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only submit requests for yourself.")


def _employee_exists(db: Session, employee_id: int) -> None:
    if not db.get(Employee, employee_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "employee_id does not exist.")


# ---- attendance requests --------------------------------------------------------------------------------------------


@router.get("/attendance-requests", response_model=Page[AttendanceRequestOut])
def list_attendance(
    status_filter: str | None = Query(None, alias="status"),
    employee_id: int | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(25, ge=1, le=200),
    actor: User = Depends(require("read:attendance")),
    db: Session = Depends(get_db),
) -> Page[AttendanceRequestOut]:
    stmt = select(AttendanceRequest)
    if not access.allows(actor, "approve:attendance"):
        employee_id = actor.employee_id or -1
    if employee_id:
        stmt = stmt.where(AttendanceRequest.employee_id == employee_id)
    if status_filter:
        stmt = stmt.where(AttendanceRequest.status == status_filter)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AttendanceRequest.id.desc()).offset((page - 1) * size).limit(size)).all()
    return Page(items=list(rows), total=total, page=page, size=size)


@router.post("/attendance-requests", response_model=AttendanceRequestOut, status_code=status.HTTP_201_CREATED)
def create_attendance(body: AttendanceRequestIn, actor: User = Depends(require("write:attendance")), db: Session = Depends(get_db)) -> AttendanceRequest:
    _employee_exists(db, body.employee_id)
    _own_or_manager(actor, body.employee_id, "attendance")
    row = AttendanceRequest(**body.model_dump(), added_by=actor.full_name)
    db.add(row)
    db.flush()
    audit.record(db, actor, "create", "attendance_request", row.id)
    db.commit()
    return row


@router.patch("/attendance-requests/{request_id}/decision", response_model=AttendanceRequestOut)
def decide_attendance(request_id: int, body: Decision, actor: User = Depends(require("approve:attendance")), db: Session = Depends(get_db)) -> AttendanceRequest:
    row = db.get(AttendanceRequest, request_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found.")
    if row.status != "Pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Request is already {row.status}.")
    row.status = body.status
    audit.record(db, actor, body.status.lower(), "attendance_request", row.id)
    db.commit()
    return row


# ---- leave requests -------------------------------------------------------------------------------------------------


@router.get("/leave-requests", response_model=Page[LeaveRequestOut])
def list_leave(
    status_filter: str | None = Query(None, alias="status"),
    employee_id: int | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(25, ge=1, le=200),
    actor: User = Depends(require("read:leave")),
    db: Session = Depends(get_db),
) -> Page[LeaveRequestOut]:
    stmt = select(LeaveRequest)
    if not access.allows(actor, "approve:leave"):
        employee_id = actor.employee_id or -1
    if employee_id:
        stmt = stmt.where(LeaveRequest.employee_id == employee_id)
    if status_filter:
        stmt = stmt.where(LeaveRequest.status == status_filter)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(LeaveRequest.id.desc()).offset((page - 1) * size).limit(size)).all()
    return Page(items=list(rows), total=total, page=page, size=size)


@router.post("/leave-requests", response_model=LeaveRequestOut, status_code=status.HTTP_201_CREATED)
def create_leave(body: LeaveRequestIn, actor: User = Depends(require("write:leave")), db: Session = Depends(get_db)) -> LeaveRequest:
    _employee_exists(db, body.employee_id)
    _own_or_manager(actor, body.employee_id, "leave")
    row = LeaveRequest(**body.model_dump())
    db.add(row)
    db.flush()
    audit.record(db, actor, "create", "leave_request", row.id, {"type": row.leave_type})
    db.commit()
    return row


@router.patch("/leave-requests/{request_id}/decision", response_model=LeaveRequestOut)
def decide_leave(request_id: int, body: Decision, actor: User = Depends(require("approve:leave")), db: Session = Depends(get_db)) -> LeaveRequest:
    row = db.get(LeaveRequest, request_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found.")
    if row.status != "Pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Request is already {row.status}.")
    row.status = body.status
    audit.record(db, actor, body.status.lower(), "leave_request", row.id)
    db.commit()
    return row


# ---- generic catalog screens ----------------------------------------------------------------------------------------


# Shared option lists (constants and module catalogs such as shifts, leave types and reason types) that every signed-in
# user may read, because the self-service request forms draw their selects from them.
SHARED_PREFIXES = ("constant-", "catalog-")
SHARED_SCREENS = {"project"}  # the Work Sheet form lets an employee pick the project they worked on


def _record_screen(screen: str, actor: User | None = None, verb: str = "read") -> str:
    """Request rows live under `req:<screen>` and are only reachable through /requests, which applies their visibility rules.
    Per-employee payroll lists (`payroll-*`: recurring allowances, opening PF, funds, ...) also need the payroll permission."""
    if screen.startswith("req:") or len(screen) > 80:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown screen.")
    if screen.startswith("payroll-") and actor is not None and not access.allows(actor, f"{verb}:payroll"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission {verb}:payroll")
    return screen


@router.get("/records/{screen}", response_model=Page[RecordOut])
def list_records(
    screen: str,
    page: int = Query(1, ge=1),
    size: int = Query(25, ge=1, le=200),
    actor: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Page[RecordOut]:
    _record_screen(screen, actor, "read")
    payroll_list = screen.startswith("payroll-") and access.allows(actor, "read:payroll")  # Finance reads the payroll lists without the general record permission
    if not access.allows(actor, "read:record") and not (screen.startswith(SHARED_PREFIXES) or screen in SHARED_SCREENS or payroll_list):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission read:record")
    stmt = select(ListRecord).where(ListRecord.screen == screen, ListRecord.is_deleted.is_(False))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    if scope.is_limited(actor) and not screen.startswith(SHARED_PREFIXES):  # per-employee lists: leave out the employees of other entities
        hidden = scope.hidden_codes(db, actor)
        kept = [row for row in db.scalars(stmt.order_by(ListRecord.id)) if scope.visible_record(row.cells, hidden)]
        return Page(items=kept[(page - 1) * size: page * size], total=len(kept), page=page, size=size)
    rows = db.scalars(stmt.order_by(ListRecord.id).offset((page - 1) * size).limit(size)).all()
    return Page(items=list(rows), total=total, page=page, size=size)


@router.post("/records/{screen}", response_model=RecordOut, status_code=status.HTTP_201_CREATED)
def create_record(screen: str, body: RecordIn, actor: User = Depends(require("write:record")), db: Session = Depends(get_db)) -> ListRecord:
    _record_screen(screen, actor, "write")
    row = ListRecord(screen=screen, cells=body.cells, status=body.status, created_by=actor.full_name)
    db.add(row)
    db.flush()
    audit.record(db, actor, "create", f"record:{screen}", row.id)
    db.commit()
    return row


@router.post("/records/{screen}/bulk", status_code=status.HTTP_201_CREATED)
def create_records(screen: str, body: RecordBulkIn, actor: User = Depends(require("write:record")), db: Session = Depends(get_db)) -> dict[str, int]:
    """Several rows at once (a Day Close for everybody a filter matches)."""
    _record_screen(screen, actor, "write")
    for item in body.items:
        db.add(ListRecord(screen=screen, cells=item.cells, status=item.status, created_by=actor.full_name))
    audit.record(db, actor, "create", f"record:{screen}", 0, {"count": len(body.items)})
    db.commit()
    return {"created": len(body.items)}


@router.put("/records/{screen}/{record_id}", response_model=RecordOut)
def update_record(screen: str, record_id: int, body: RecordIn, actor: User = Depends(require("write:record")), db: Session = Depends(get_db)) -> ListRecord:
    from datetime import date as _date

    from app.services import shift_freeze
    from app.services.attendance import SHIFT_SCREEN

    row = db.get(ListRecord, record_id)
    if not row or row.screen != _record_screen(screen, actor, "write") or row.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found.")
    if screen == SHIFT_SCREEN and shift_freeze.timing_changed(row.cells, body.cells):
        from app.services import attendance as att

        old_name = str(row.cells[0]) if isinstance(row.cells, list) and row.cells else ""
        today = _date.today()
        cycle = att.cycle_start_day(db)
        # Open cycle that contains today (named by the month it ends in); freeze only before its 26th.
        if cycle > 1 and today.day >= cycle:
            end_year, end_month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        else:
            end_year, end_month = today.year, today.month
        cycle_first, _ = att.period_of(cycle, end_year, end_month)
        shift_freeze.freeze_past_uses(
            db, old_name=old_name, old_cells=list(row.cells or []), effective=cycle_first, actor=actor.full_name or actor.username,
        )
    row.cells = body.cells
    row.status = body.status
    row.modified_by = actor.full_name
    audit.record(db, actor, "update", f"record:{screen}", row.id)
    db.commit()
    return row


@router.delete("/records/{screen}/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_record(screen: str, record_id: int, actor: User = Depends(require("delete:record")), db: Session = Depends(get_db)) -> None:
    row = db.get(ListRecord, record_id)
    if not row or row.screen != _record_screen(screen, actor, "delete") or row.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found.")
    row.is_deleted = True
    audit.record(db, actor, "delete", f"record:{screen}", row.id)
    db.commit()


# ---- settings screens -----------------------------------------------------------------------------------------------

DEVICE_KEY_FIELDS = ("deviceKey", "deviceKeyHash", "deviceKeyHint")  # services/punches.py: never read or written through the generic settings routes


@router.get("/settings/{screen}", response_model=dict[str, str])
def get_settings_values(screen: str, _: User = Depends(require("read:setting")), db: Session = Depends(get_db)) -> dict[str, str]:
    if screen.startswith("secret:"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "These settings have their own screen.")
    rows = db.scalars(select(SettingValue).where(SettingValue.screen == screen, SettingValue.field.notin_(DEVICE_KEY_FIELDS)))  # the device key (its hash and hint) has its own screen
    return {row.field: row.value for row in rows}


@router.put("/settings/{screen}", response_model=dict[str, str])
def save_settings_values(screen: str, body: SettingsPayload, actor: User = Depends(require("write:setting")), db: Session = Depends(get_db)) -> dict[str, str]:
    if screen.startswith("secret:"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "These settings have their own screen.")
    existing = {row.field: row for row in db.scalars(select(SettingValue).where(SettingValue.screen == screen))}
    for field, value in body.values.items():
        if field in DEVICE_KEY_FIELDS:
            continue  # rotated with Get Device Key, never typed in
        if field in existing:
            existing[field].value = value
        else:
            db.add(SettingValue(screen=screen, field=field, value=value))
    audit.record(db, actor, "update", f"setting:{screen}", screen, {"fields": sorted(body.values)})
    db.commit()
    rows = db.scalars(select(SettingValue).where(SettingValue.screen == screen, SettingValue.field.notin_(DEVICE_KEY_FIELDS)))
    return {row.field: row.value for row in rows}


# ---- audit ----------------------------------------------------------------------------------------------------------


@router.get("/audit-logs", response_model=Page[AuditOut])
def list_audit(
    resource: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    actor: User = Depends(require("read:audit")),
    db: Session = Depends(get_db),
) -> Page[AuditOut]:
    stmt = select(AuditLog)
    if not access.is_developer(actor):  # what the developer does is not shown to anybody else
        stmt = stmt.where(AuditLog.user_id.is_(None) | AuditLog.user_id.not_in(select(User.id).where(User.role == SYSTEM_DEVELOPER)))
    if resource:
        stmt = stmt.where(AuditLog.resource == resource)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * size).limit(size)).all()
    return Page(items=list(rows), total=total, page=page, size=size)

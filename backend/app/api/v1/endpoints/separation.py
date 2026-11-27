"""Final Settlement run and the exit interview form. Exit and clearance requests use /requests."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require
from app.api.v1.endpoints.attendance import OrgFilter, _details
from app.db.session import get_db
from app.models import ListRecord, User
from app.services import audit
from app.services import separation as sep
from app.services import separation_policy

router = APIRouter(prefix="/separation", tags=["separation"])
HR = "write:payroll"


class FnfRow(BaseModel):
    exit_id: int
    employee_id: int
    code: str
    name: str
    details: dict[str, str]
    exit_type: str
    leaving_date: str
    total: Decimal
    note: str
    breakup: dict[str, Any]


def _preview(db: Session, org: OrgFilter) -> list[FnfRow]:
    rows = []
    org.exits = True
    for exit_row, data, employee in sep.exits_ready(db, org.employees(db)):
        values = data.get("values") or {}
        try:
            slip = sep.settle(db, exit_row, employee, "preview")
            note, total = "", slip.net
            breakup = {"gross": str(slip.gross), "additions": str(slip.additions), "deductions": str(slip.deductions), "tax": str(slip.tax), "proRata": (slip.lines or {}).get("proRata")}
        except ValueError as problem:
            note, total, breakup = str(problem).split(": ", 1)[-1], Decimal(0), {}
        rows.append(FnfRow(exit_id=exit_row.id, employee_id=employee.id, code=employee.code, name=employee.name, details=_details(employee),
                           exit_type=str(values.get("ExitType", "")), leaving_date=str(values.get("LeavingDate", "")), total=total, note=note, breakup=breakup))
    return rows


@router.get("/policy")
def policy(exit_type: str, reason: str = "", notice_status: str = "", leaving_date: str = "", resignation_date: str = "", _: User = Depends(require("read:request")), db: Session = Depends(get_db)) -> dict[str, Any] | None:
    """What a chosen separation reason means (rehire eligibility, cooling off, notice deduction), for the exit form to show before it is saved."""
    category = separation_policy.CATEGORY.get(exit_type)
    if category is None:
        return None
    values = {"ExitType": exit_type, separation_policy.REASON_KEY[category]: reason, "NoticeStatus": notice_status, "LeavingDate": leaving_date, "ResignationDate": resignation_date}
    return separation_policy.evaluate(db, values)


@router.post("/final-settlement/preview", response_model=list[FnfRow])
def preview(org: OrgFilter = Depends(), _: User = Depends(require(HR)), db: Session = Depends(get_db)) -> list[FnfRow]:
    """Exited employees ready for settlement with the computed amount. Nothing is saved: the session is rolled back."""
    try:
        return _preview(db, org)
    finally:
        db.rollback()


class SettleIn(BaseModel):
    exit_ids: list[int] = Field(min_length=1, max_length=2000)


@router.post("/final-settlement/save")
def save(body: SettleIn, org: OrgFilter = Depends(), actor: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, Any]:
    wanted, made, skipped = set(body.exit_ids), 0, []
    org.exits = True
    for exit_row, _data, employee in sep.exits_ready(db, org.employees(db)):
        if exit_row.id not in wanted:
            continue
        try:
            sep.settle(db, exit_row, employee, actor.full_name)
            made += 1
        except ValueError as problem:
            skipped.append(str(problem))
    db.flush()
    audit.record(db, actor, "run", "final_settlement", "", {"count": made})
    db.commit()
    return {"settlements": made, "skipped": skipped}


class InterviewIn(BaseModel):
    template: str = Field(max_length=120)
    answers: list[dict[str, str]] = Field(max_length=100)
    evaluation: str = Field(default="Satisfactory", max_length=40)
    remarks: str = Field(default="", max_length=2000)
    interview_date: str = ""


@router.put("/interviews/{interview_id}")
def complete_interview(interview_id: int, body: InterviewIn, actor: User = Depends(require("approve:request")), db: Session = Depends(get_db)) -> dict[str, str]:
    row = db.get(ListRecord, interview_id)
    if not row or row.screen != sep.INTERVIEW or row.is_deleted or not row.cells or not isinstance(row.cells[0], dict):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exit interview not found.")
    data = dict(row.cells[0])
    data.update(template=body.template, answers=body.answers, evaluation=body.evaluation, remarks=body.remarks, status="Completed",
                interviewDate=body.interview_date or datetime.now().strftime("%Y-%m-%d"), interviewedBy=actor.full_name)
    data["approvals"] = [*data.get("approvals", []), {"by": actor.full_name, "status": "Completed", "at": sep._stamp(), "remark": body.remarks}]
    row.cells, row.status, row.modified_by = [data], "Completed", actor.full_name
    sep.update_exit(db, (data.get("values") or {}).get("ExitId", ""), interview="Completed")
    audit.record(db, actor, "complete", "exit_interview", interview_id)
    db.commit()
    return {"status": "Completed"}


@router.get("/ready-count")
def ready_count(org: OrgFilter = Depends(), _: User = Depends(require(HR)), db: Session = Depends(get_db)) -> dict[str, int]:
    org.exits = True
    return {"count": len(sep.exits_ready(db, org.employees(db)))}


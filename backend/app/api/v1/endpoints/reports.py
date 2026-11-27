"""Report generation: GET /reports/{id}. HR roles only; payroll reports also need the payroll permission."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.v1.endpoints.attendance import OrgFilter
from app.db.session import get_db
from app.models import EmployeeSalary, User
from app.services import access, audit, bank_advice, payslip_sheet, report_xlsx
from app.services.entity import processing_entity
from app.services import reports as engine

router = APIRouter(prefix="/reports", tags=["reports"])
RESERVED = {"extras"}


def _run(report_id: str, request: Request, org: OrgFilter, actor: User, db: Session) -> tuple[engine.Result, engine.Ctx]:
    """Check what the login may read, build the context from the query and run the report."""
    if report_id in engine.PAYROLL_IDS:
        if not access.allows(actor, "read:payroll"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission read:payroll")
    elif not access.allows(actor, "approve:attendance"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission approve:attendance")
    if report_id in engine.SENSITIVE_IDS and not access.allows(actor, "read:sensitive"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission read:sensitive")
    params = {key: value for key, value in request.query_params.items()}
    toggles = {key[2:]: value.upper() == "ON" for key, value in params.items() if key.startswith("t_")}
    if params.get("in_active_employees") == "inactive employees":  # the In-Active Employees choice of the attendance forms: the people who are no longer active
        org.inactive = True
        employees = [e for e in org.employees(db) if e.account_status != "Active"]
    else:
        employees = org.employees(db)
    entities = {item.strip().lower() for item in params.get("processing_entity", "").split("|") if item.strip().lower() not in ("", "--all--", "all")}
    if entities:  # the "Processing Entity" filter: only the people those companies pay
        salaries = {salary.employee_id: salary for salary in db.scalars(select(EmployeeSalary))}
        employees = [e for e in employees if processing_entity(e, salaries.get(e.id)).lower() in entities]
    ctx = engine.Ctx(db=db, employees=employees, p=params, extras={item for item in params.get("extras", "").split("|") if item}, toggles=toggles)
    try:
        result = engine.run(report_id, ctx)
    except engine.ReportError as problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(problem)) from None
    if result.supported and not result.rows and not result.note and params.get("duration") == "Till Yesterday":
        start, end = ctx.period()
        if end < start:  # From Date is today: "Till Yesterday" leaves today out, so nothing is left
            result.note = "Duration is Till Yesterday, so today is not included. Choose Duration Today, or start From Date on an earlier day."
    return result, ctx


@router.get("/{report_id}")
def generate(
    report_id: str, request: Request, org: OrgFilter = Depends(), actor: User = Depends(current_user), db: Session = Depends(get_db),
) -> dict[str, Any]:
    result, ctx = _run(report_id, request, org, actor, db)
    audit.record(db, actor, "generate", "report", report_id[:60], {"rows": len(result.rows)})
    db.commit()
    return {
        "id": report_id, "title": result.title, "subtitle": result.subtitle, "columns": result.columns, "rows": result.rows, "supported": result.supported, "note": result.note, "headers": {str(k): v for k, v in result.headers.items()}, "spans": [{"label": label, "span": span} for label, span in result.spans], "chart": result.chart, "documents": result.documents, "footer": result.footer,
        "printed_by": actor.full_name, "printed_on": datetime.now().strftime("%d/%B/%Y %I:%M %p"), "employees": len(ctx.employees),
        "excel": result.export is not None, "csv": result.csv, "company": payslip_sheet.company(db) if result.export is not None else "",
    }


@router.get("/{report_id}/xlsx")
def download_xlsx(
    report_id: str, request: Request, org: OrgFilter = Depends(), actor: User = Depends(current_user), db: Session = Depends(get_db),
) -> Response:
    """The Excel workbook of a report that has its own layout (`Result.export`), made from the same filters as the screen."""
    result, _ = _run(report_id, request, org, actor, db)
    if result.export is None and not result.rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This report has no Excel table.")
    audit.record(db, actor, "export", "report", report_id[:60], {"rows": len(result.rows)})
    db.commit()
    content = (report_xlsx.build(payslip_sheet.company(db), result.title, result.export) if result.export is not None
               else report_xlsx.plain(result.title, result.columns, result.rows, result.headers, result.spans))
    name = "".join((result.file_name or result.title).split()) + ".xlsx"
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{report_id}/csv")
def download_csv(
    report_id: str, request: Request, org: OrgFilter = Depends(), actor: User = Depends(current_user), db: Session = Depends(get_db),
) -> Response:
    """The upload file of a report that is a bank sheet (`Result.csv`), made from the same filters as the screen."""
    result, _ = _run(report_id, request, org, actor, db)
    if not result.csv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This report has no CSV file.")
    audit.record(db, actor, "export", "report", report_id[:60], {"rows": len(result.rows), "format": result.title})
    db.commit()
    return Response(bank_advice.table_csv(result.columns, result.rows), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{result.file_name or "report"}.csv"'})

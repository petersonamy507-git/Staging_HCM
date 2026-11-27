"""Employee data accuracy for HR: counts per rule and the employees behind each one."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import require
from app.db.session import get_db
from app.models import User
from app.services import data_quality

router = APIRouter(prefix="/data-quality", tags=["data-quality"])


@router.get("/summary")
def summary(_: User = Depends(require("approve:employee")), db: Session = Depends(get_db)) -> dict[str, Any]:
    return data_quality.summary(db)


@router.get("/issues")
def issues(
    rule: str, page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=200), _: User = Depends(require("approve:employee")), db: Session = Depends(get_db),
) -> dict[str, Any]:
    if rule not in data_quality.BY_ID:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown check.")
    items = data_quality.check(db)[rule]
    chunk = items[(page - 1) * size: page * size]
    return {
        "rule": data_quality.BY_ID[rule].title, "total": len(items), "page": page, "size": size,
        "items": [{"employee_id": e.id, "code": e.code, "name": e.name, "designation": e.designation, "station": e.station, "department": e.department.name if e.department else "", "detail": detail} for e, detail in chunk],
    }

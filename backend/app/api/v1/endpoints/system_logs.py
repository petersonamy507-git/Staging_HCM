from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import require, require_any
from app.db.session import get_db
from app.models import User
from app.services import access, scope, system_log

router = APIRouter(tags=["system-logs"])

TEXT_KEYS = ("employeeName", "code", "iPAddress", "screenResolution", "module", "logType", "from", "to")


def _filters(request: Request) -> dict[str, list[str]]:
    """The filters of the screen from the query string: only the known names, empty values dropped, dates as yyyy-mm-dd."""
    found: dict[str, list[str]] = {}
    for key, value in request.query_params.multi_items():
        if key in (*system_log.MULTI_FILTERS, *TEXT_KEYS) and value.strip():
            found.setdefault(key, []).append(value.strip()[:190])
    for key in ("from", "to"):
        if key in found:
            try:
                date.fromisoformat(found[key][0])
            except ValueError:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{key} must be a date (yyyy-mm-dd).") from None
    return found


@router.get("/system-logs/data")
def data_logs(request: Request, actor: User = Depends(require("read:datalog")), db: Session = Depends(get_db)) -> dict:
    """Organization > System Logs > Data Logs: sign-ins, sign-outs and what people did, newest first."""
    return system_log.data_rows(db, _filters(request), scope.is_limited(actor), not access.is_developer(actor))


@router.get("/system-logs/last-logins")
def last_logins(request: Request, actor: User = Depends(require("read:lastlogin")), db: Session = Depends(get_db)) -> dict:
    """Organization > System Logs > User Last Login: each login's latest successful sign-in."""
    return system_log.last_logins(db, _filters(request), scope.is_limited(actor), not access.is_developer(actor))


@router.get("/system-logs/options")
def log_options(actor: User = Depends(require_any("read:datalog", "read:lastlogin")), db: Session = Depends(get_db)) -> dict:
    """The people and the organisation values the filters of the two tabs offer."""
    return system_log.options(db, scope.is_limited(actor), not access.is_developer(actor))

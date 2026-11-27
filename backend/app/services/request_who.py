"""Who a request is for, written the way the request screens read it (name, code and the details snapshot used by their filters)."""

from __future__ import annotations

from typing import Any

from app.models import Employee
from app.services import reports as report_service


def snapshot(e: Employee) -> dict[str, str]:
    text = lambda name: str(getattr(e, name, "") or "")  # noqa: E731
    return {
        "code": e.code, "punch": text("punch"), "name": e.name, "username": text("username"), "cnic": text("cnic"), "emirates": text("emirates_id"), "country": text("country"),
        "province": text("province"), "city": text("city"), "area": text("area"), "vendor": text("vendor"), "station": text("station"), "department": report_service.dept(e),
        "sub": text("sub_department"), "group": text("employee_group"), "designation": text("designation"), "division": text("division"), "grade": text("grade"),
        "reportsTo": text("reports_to"), "role": text("role_name") or text("role"), "accountStatus": text("account_status"),
        "mAtt": "Yes" if getattr(e, "manual_attendance", False) else "No", "wAtt": "Yes" if getattr(e, "web_attendance", False) else "No", "joining": text("joining_date"),
    }


def describe(e: Employee) -> dict[str, Any]:
    """The `employee`, `code` and `snap` entries of a request."""
    return {"employee": e.name, "code": e.code, "snap": snapshot(e)}

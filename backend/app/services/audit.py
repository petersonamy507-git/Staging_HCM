from sqlalchemy.orm import Session

from app.models import AuditLog, User


def record(db: Session, user: User | None, action: str, resource: str, resource_id: object = "", detail: dict | None = None) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            action=action,
            resource=resource,
            resource_id=str(resource_id),
            detail=detail,
        )
    )


# Employee fields whose changes feed the Employee History report: attribute -> "Change in ..." label as the report shows it.
EMPLOYEE_CHANGES = {
    "code": "Change in Employee Code", "punch": "Change in Employee Punch Code", "station": "Change in Station", "country": "Change in Employee Country",
    "province": "Change in Employee Province", "city": "Change in Employee City", "area": "Change in Employee Area", "vendor": "Change in Employee Vendor",
    "department": "Change in Employee Department", "sub_department": "Change in Employee Subdepartment", "designation": "Change in Employee Designation",
    "division": "Change in Employee Division", "employee_group": "Change in Employee Group", "grade": "Change in Employee Grade",
    "reports_to": "Change in Employee Reports To", "cnic": "Change in Employee CNIC", "employment_status": "Change in Employee Status", "account_status": "Change in Status",
}
PROFILE_CHANGES = {"ConfirmationDate": "Change in Confirmation Date", "MobileNo": "Change in Employee MobileNo", "Address": "Change in Employee Address", "AccountNo": "Change in Employee Account No"}


def employee_snapshot(employee) -> dict[str, str]:
    """The tracked values of an employee, as text, taken before an edit and again after it."""
    snap = {key: str(getattr(employee, key, "") or "") for key in EMPLOYEE_CHANGES if key != "department"}
    snap["department"] = employee.department.name if employee.department else ""
    stored = employee.profile or {}
    snap.update({f"profile:{key}": str(stored.get(key) or "") for key in PROFILE_CHANGES})
    return snap


def employee_changes(before: dict[str, str], after: dict[str, str]) -> list[dict[str, str]]:
    labels = {**EMPLOYEE_CHANGES, **{f"profile:{key}": label for key, label in PROFILE_CHANGES.items()}}
    return [{"type": label, "from": before.get(key, "") or "--", "to": after.get(key, "") or "--"} for key, label in labels.items() if before.get(key, "") != after.get(key, "")]

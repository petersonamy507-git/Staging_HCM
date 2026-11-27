"""What an Employee Profile Request or Employee Info Request may carry in its hidden ``payload``.

Both screens reuse the employee form: the browser files the form's values as ``data["payload"]`` and, when the request is approved, sends that payload to the employee API
with the approver's sign-in. The payload is therefore the requester's text acted on with the approver's rights, and it is not what the approver reads on the list. The rules:

* Only these two screens keep a ``payload``; any other request loses it.
* A payload never carries a password (``login_password``): a login gets its password from HR, from a password-setup link or from the default.
* A new employee's Role Template must give nothing beyond what every employee has, unless the requester manages roles and holds those permissions (the same rule as
  the employee form, ``_check_template_hand_out``). A payroll figure in the profile (``_salary``) needs ``write:payroll``; the watch list flag is never taken.
* An info request changes only ordinary employee fields: never the Role Template, the account status or the User Name (the login's address), and of the profile's
  internal parts only education, work history and documents.
* What the approver reads is written here, from the payload and the record as it is now: the "old -> new" summary of an info request (``values``) and the Role Template,
  User Name and status shown for a new employee (``snap``). A summary typed by the requester is not kept.

``clean`` is used when a request is filed (it raises ``ValueError`` with a message for the person). ``for_reading`` cleans a request filed before these rules existed,
without raising, so an approver's browser never receives the parts that are refused today.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.permissions import ROLE_PERMISSIONS
from app.models import Employee, User
from app.schemas.hr import EmployeeIn
from app.services import access

PROFILE, INFO = "employee-profile-request", "employee-info-request"
SCREENS = {PROFILE, INFO}
CHECKED = "payloadChecked"  # set by the server on a payload it has cleaned; never taken from the requester
DEFAULT_TEMPLATE = "User"
EMPLOYEE_FIELDS = set(EmployeeIn.model_fields) - {"login_password"}
ACCOUNT_FIELDS = {"role_name": "Role Template", "account_status": "Status", "username": "User Name (email)", "login_password": "Password"}
INFO_FIELDS = EMPLOYEE_FIELDS - {"profile"} - set(ACCOUNT_FIELDS)
INFO_PROFILE_PARTS = {"_education", "_work_history", "_documents"}  # the internal (underscore) parts of the profile a request may change
SNAP_OF = {"code": "code", "punch": "punch", "name": "name", "role": "role_name", "username": "username", "accountStatus": "account_status", "cnic": "cnic", "designation": "designation",
           "station": "station", "group": "employee_group", "grade": "grade"}


def _plain_template(db: Session | None, template: str) -> bool:
    """Whether the Role Template gives nothing beyond what every employee has."""
    if db is None:
        return (template or "").strip().lower() in ("", "user", "employee")
    return not (access.template_permissions(db, template) - set(ROLE_PERMISSIONS["employee"]))


def _show(value: Any) -> str:
    return "updated" if isinstance(value, (dict, list)) else (str(value if value is not None else "").strip() or "--")


def _label(key: str) -> str:
    out = key.lstrip("_").replace("_", " ")
    return "".join(f" {char}" if char.isupper() and index and out[index - 1].islower() else char for index, char in enumerate(out))


def _profile_request(db: Session | None, actor: User | None, data: dict[str, Any], strict: bool) -> None:
    raw = data.get("payload")
    if not isinstance(raw, dict):
        if strict:
            raise ValueError("The request has no employee details.")
        data.pop("payload", None)
        return
    payload = {key: value for key, value in raw.items() if key in EMPLOYEE_FIELDS}
    if strict:
        try:
            EmployeeIn.model_validate(payload)
        except ValidationError as problem:
            first = problem.errors()[0]
            raise ValueError(f"The employee details are not valid ({'.'.join(str(part) for part in first.get('loc', ()))}: {first.get('msg', '')}).") from None
    template = str(payload.get("role_name") or DEFAULT_TEMPLATE)
    if not _plain_template(db, template):
        may = strict and db is not None and actor is not None and access.allows(actor, "write:access") and access.may_hand_out(actor, access.template_permissions(db, template))
        if strict and not may:
            raise ValueError(f'A request cannot give the Role Template "{template}". Choose {DEFAULT_TEMPLATE}; HR gives the template once the employee exists.')
        if not may:
            template = DEFAULT_TEMPLATE
    payload["role_name"] = template
    profile = payload.get("profile")
    if isinstance(profile, dict):
        profile = {key: value for key, value in profile.items() if key != "_watch"}
        if "_salary" in profile and not (strict and actor is not None and access.allows(actor, "write:payroll")):
            profile.pop("_salary")  # a salary is set by somebody who may write payroll, on the employee form or Salary Setup
        payload["profile"] = profile
    elif "profile" in payload:
        payload["profile"] = None
    data["payload"] = payload
    snap = dict(data.get("snap") or {}) if isinstance(data.get("snap"), dict) else {}
    for shown, field in SNAP_OF.items():
        if field in payload:
            snap[shown] = str(payload.get(field) or "")
    data["snap"] = snap
    data["employee"], data["code"] = str(payload.get("name") or ""), str(payload.get("code") or "")
    if strict:
        data.pop("employeeId", None)  # a request for somebody who is not an employee yet


def _info_request(db: Session | None, data: dict[str, Any], strict: bool) -> None:
    raw = data.get("payload")
    employee = None
    if db is not None:
        try:
            employee = db.get(Employee, int(data.get("employeeId")))
        except (TypeError, ValueError):
            employee = None
    if not isinstance(raw, dict) or (strict and employee is None):
        if strict:
            raise ValueError("Select the employee and change at least one detail.")
        data.pop("payload", None)
        return
    changes = raw.get("changes") if isinstance(raw.get("changes"), dict) else {}
    profile = raw.get("profile") if isinstance(raw.get("profile"), dict) else {}
    refused = sorted(ACCOUNT_FIELDS.get(key, key) for key in changes if key not in INFO_FIELDS)
    refused += sorted(_label(key) for key in profile if key.startswith("_") and key not in INFO_PROFILE_PARTS)
    if refused and strict:
        raise ValueError(f"These cannot be changed through a request: {', '.join(refused)}. Ask HR to change them on the employee's record.")
    changes = {key: value for key, value in changes.items() if key in INFO_FIELDS}
    profile = {key: value for key, value in profile.items() if not key.startswith("_") or key in INFO_PROFILE_PARTS}
    if strict and not changes and not profile:
        raise ValueError("Nothing was changed.")
    data["payload"] = {"changes": changes, "profile": profile}
    if strict and employee is not None:  # what the approver reads: every change, old value and new, taken from the record and the payload
        stored = employee.profile or {}
        summary = {_label(key): f"{_show(getattr(employee, key, ''))} -> {_show(value)}" for key, value in changes.items()}
        summary.update({_label(key): f"{_show(stored.get(key))} -> {_show(value)}" for key, value in profile.items()})
        data["values"] = summary


def clean(db: Session, actor: User, screen: str, data: dict[str, Any]) -> None:
    """Clean the payload of a request being filed, in place; raises ValueError when it asks for something a request may not carry."""
    data.pop(CHECKED, None)
    if screen not in SCREENS:
        data.pop("payload", None)
        return
    if "payload" not in data:
        return  # nothing to apply on approval: the request is only its visible values
    if screen == PROFILE:
        _profile_request(db, actor, data, strict=True)
    else:
        _info_request(db, data, strict=True)
    data[CHECKED] = True


def for_reading(db: Session | None, screen: str, data: dict[str, Any]) -> dict[str, Any]:
    """The request as an approver's browser may receive it: one filed before the payload rules is cleaned now (a copy; the stored row is left as it is)."""
    if "payload" not in data or (screen in SCREENS and data.get(CHECKED) is True):
        return data
    data = dict(data)
    if screen not in SCREENS:
        data.pop("payload", None)
    elif screen == PROFILE:
        _profile_request(db, None, data, strict=False)
    else:
        _info_request(db, data, strict=False)
    return data

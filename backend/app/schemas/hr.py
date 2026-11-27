from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.schemas.auth import strong_password
from app.schemas.common import ORMModel

ATTENDANCE_STATUS = {"Pending", "Approved", "Rejected"}
LEAVE_STATUS = ATTENDANCE_STATUS


class DepartmentIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(default="", max_length=30)
    station: str = Field(default="", max_length=120)
    is_active: bool = True
    head: str = Field(default="", max_length=160)
    description: str | None = None


class DepartmentOut(ORMModel, DepartmentIn):
    id: int
    created_by: str = ""
    modified_by: str = ""
    created_at: datetime
    updated_at: datetime


class EmployeeIn(BaseModel):
    code: str = Field(default="", max_length=30)  # blank on a new employee: the next code is generated
    name: str = Field(min_length=2, max_length=160)
    punch: str = ""
    cnic: str = ""
    emirates_id: str = ""
    username: str = ""
    account_status: str = "Active"
    employment_status: str = "Permanent"
    country: str = ""
    province: str = ""
    city: str = ""
    area: str = ""
    station: str = ""
    department_id: int | None = None
    sub_department: str = ""
    employee_group: str = ""
    designation: str = ""
    division: str = ""
    grade: str = ""
    joining_date: str = ""
    vendor: str = ""
    role_name: str = "Employee"
    manual_attendance: bool = False
    web_attendance: bool = True
    reports_to: str = ""
    birthday: str = ""
    anniversary: str = ""
    # Personal, banking, document and history details. HR only; omit it to leave the stored profile unchanged.
    profile: dict[str, Any] | None = None
    # Write-only. A new employee gets a login with this password (needs the official email in `username`); on Edit Employee it sets a new password for the existing login (or creates one).
    login_password: str = Field(default="", max_length=200, repr=False)

    @field_validator("login_password")
    @classmethod
    def _login_password(cls, value: str) -> str:
        if not value:
            return value
        if len(value) < 8:
            raise ValueError("must be at least 8 characters")
        return strong_password(value)

    @field_validator("account_status")
    @classmethod
    def _status(cls, value: str) -> str:
        if value not in {"Active", "Inactive"}:
            raise ValueError("account_status must be Active or Inactive")
        return value


class EmployeeOut(ORMModel, EmployeeIn):
    id: int
    login_password: str = Field(default="", exclude=True)  # write-only: never sent back
    department_name: str | None = None
    created_at: datetime
    updated_at: datetime
    created_by: str = ""
    modified_by: str = ""
    watch: str = "Whitelist"
    has_documents: bool = False
    has_assets: bool = False
    # `profile` (inherited) is only filled by the single-employee endpoint, and only for roles holding read:sensitive.


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: str = "News"
    description: str = Field(min_length=1)
    start_date: str
    end_date: str
    audience: dict[str, Any] | None = None
    exempted: list[str] | None = None
    file_name: str = ""


class AnnouncementOut(ORMModel, AnnouncementIn):
    id: int
    added_by: str
    created_at: datetime


class PollIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    start_date: str = ""
    ends_on: str = ""
    question: str = Field(default="", max_length=500)
    options: list[str] | None = None
    audience: dict[str, Any] | None = None

    @field_validator("options")
    @classmethod
    def _options(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [item.strip() for item in value if item and item.strip()]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("the options must be different from each other")
        return cleaned


class PollOut(ORMModel):
    id: int
    title: str
    ends_on: str
    status: str
    options: list[str] | None = None
    added_by: str
    start_date: str = ""
    question: str = ""
    audience: dict[str, Any] | None = None
    votes: dict[str, int] = Field(default_factory=dict)  # votes per option
    my_vote: str = ""
    can_vote: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PollVoteIn(BaseModel):
    option: str = Field(min_length=1, max_length=200)


class PollStatus(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def _valid(cls, value: str) -> str:
        if value not in {"Open", "Closed"}:
            raise ValueError("status must be Open or Closed")
        return value


class AttendanceRequestIn(BaseModel):
    employee_id: int
    request_date: str
    change_type: str = Field(min_length=1, max_length=60)
    attendance_type: str = ""
    reason: str = ""


class AttendanceRequestOut(ORMModel, AttendanceRequestIn):
    id: int
    status: str
    added_by: str
    created_at: datetime


class LeaveRequestIn(BaseModel):
    employee_id: int
    leave_type: str = Field(min_length=1, max_length=60)
    from_date: str
    to_date: str
    reason: str = ""

    @field_validator("to_date")
    @classmethod
    def _order(cls, value: str, info) -> str:
        start = info.data.get("from_date")
        if start and value < start:
            raise ValueError("to_date cannot be before from_date")
        return value


class LeaveRequestOut(ORMModel, LeaveRequestIn):
    id: int
    status: str
    created_at: datetime


class Decision(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def _valid(cls, value: str) -> str:
        if value not in {"Approved", "Rejected"}:
            raise ValueError("status must be Approved or Rejected")
        return value


class RecordIn(BaseModel):
    cells: list[Any]
    status: str = ""


class RecordBulkIn(BaseModel):
    items: list[RecordIn] = Field(min_length=1, max_length=2000)


class RecordOut(ORMModel):
    id: int
    screen: str
    cells: list[Any]
    status: str
    created_by: str = ""
    modified_by: str = ""
    created_at: datetime
    updated_at: datetime


class SettingsPayload(BaseModel):
    values: dict[str, str]


class AuditOut(ORMModel):
    id: int
    user_id: int | None
    action: str
    resource: str
    resource_id: str
    detail: dict[str, Any] | None = None
    created_at: datetime


class EmployeeFlags(BaseModel):
    account_status: str | None = None
    watch: str | None = None

    @field_validator("account_status")
    @classmethod
    def _status(cls, value: str | None) -> str | None:
        if value not in {None, "Active", "Inactive"}:
            raise ValueError("account_status must be Active or Inactive")
        return value

    @field_validator("watch")
    @classmethod
    def _watch(cls, value: str | None) -> str | None:
        if value not in {None, "Whitelist", "Blacklist"}:
            raise ValueError("watch must be Whitelist or Blacklist")
        return value


class PasswordLinkRequest(BaseModel):
    employee_ids: list[int] = Field(min_length=1, max_length=500)


class PasswordLink(BaseModel):
    employee_id: int
    code: str
    name: str
    email: str
    token: str
    expires_in_hours: int

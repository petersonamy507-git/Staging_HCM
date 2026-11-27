from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.db.base import Base, TimestampMixin
from app.services import safe_html


class Announcement(Base, TimestampMixin):
    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), default="News", nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    start_date: Mapped[str] = mapped_column(String(20), nullable=False)
    end_date: Mapped[str] = mapped_column(String(20), nullable=False)
    audience: Mapped[dict | None] = mapped_column(JSON)
    exempted: Mapped[list | None] = mapped_column(JSON)
    file_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    added_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)


class Poll(Base, TimestampMixin):
    __tablename__ = "polls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    ends_on: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Open", index=True, nullable=False)
    options: Mapped[list | None] = mapped_column(JSON)
    added_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    start_date: Mapped[str] = mapped_column(String(20), default="", nullable=False, server_default="")
    question: Mapped[str] = mapped_column(String(500), default="", nullable=False, server_default="")
    # Who the poll is for (see app/services/polls.py); empty means everybody.
    audience: Mapped[dict | None] = mapped_column(JSON)


class PollVote(Base, TimestampMixin):
    """One vote of one login on a poll (changing it replaces it)."""

    __tablename__ = "poll_votes"
    __table_args__ = (UniqueConstraint("poll_id", "user_id", name="uq_poll_vote"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    poll_id: Mapped[int] = mapped_column(ForeignKey("polls.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    option: Mapped[str] = mapped_column(String(200), nullable=False)


class AttendanceRequest(Base, TimestampMixin):
    __tablename__ = "attendance_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True, nullable=False)
    request_date: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    change_type: Mapped[str] = mapped_column(String(60), nullable=False)
    attendance_type: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Pending", index=True, nullable=False)
    added_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)


class LeaveRequest(Base, TimestampMixin):
    __tablename__ = "leave_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True, nullable=False)
    leave_type: Mapped[str] = mapped_column(String(60), nullable=False)
    from_date: Mapped[str] = mapped_column(String(20), nullable=False)
    to_date: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Pending", index=True, nullable=False)


class ListRecord(Base, TimestampMixin):
    """One row of any catalog screen (Gazetted Holidays, Loan Request, Bonus, ...), keyed by route."""

    __tablename__ = "list_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    screen: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    cells: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="", index=True, nullable=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str] = mapped_column(String(160), default="", nullable=False, server_default="")
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False, server_default="")

    @validates("cells")
    def _no_active_html(self, _key: str, cells):
        """Whatever sets the cells (an endpoint, an import, a script), no text in them keeps HTML that can run (services/safe_html.py)."""
        return safe_html.clean_cells(cells)


class SettingValue(Base, TimestampMixin):
    __tablename__ = "setting_values"
    __table_args__ = (UniqueConstraint("screen", "field", name="uq_setting_screen_field"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    screen: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    field: Mapped[str] = mapped_column(String(160), nullable=False)
    value: Mapped[str] = mapped_column(Text, default="", nullable=False)


class Notification(Base, TimestampMixin):
    """One in-app message for one user (the bell): a request waiting for them, a decision on theirs, an announcement."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(30), default="info", nullable=False)  # request | decision | announcement | payslip | info
    screen: Mapped[str] = mapped_column(String(80), default="", nullable=False)  # the request screen, when there is one
    ref_id: Mapped[int | None] = mapped_column(Integer)
    audience: Mapped[str] = mapped_column(String(20), default="requester", nullable=False)  # approver | requester: which page the link opens
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)


class Letter(Base, TimestampMixin):
    """A letter written for one employee from a template: a draft HR can edit, an issued copy, or a cancelled one."""

    __tablename__ = "letters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref_no: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    subject: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    fields: Mapped[dict | None] = mapped_column(JSON)  # the extra inputs the template asked for
    status: Mapped[str] = mapped_column(String(20), default="Draft", index=True, nullable=False)  # Draft | Issued | Cancelled
    source: Mapped[str] = mapped_column(String(20), default="hr", nullable=False)  # hr | request | auto
    request_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    issued_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime)
    note: Mapped[str] = mapped_column(String(500), default="", nullable=False)


class Ticket(Base, TimestampMixin):
    """Help Desk: an issue or concern an employee raises with HR, with a thread of comments."""

    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref_no: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    raised_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(60), default="Other", index=True, nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), default="Normal", index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Open", index=True, nullable=False)  # Open | In Progress | Resolved | Closed
    confidential: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # a grievance only HR can read
    assigned_to_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolution: Mapped[str] = mapped_column(Text, default="", nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)


class TicketComment(Base, TimestampMixin):
    __tablename__ = "ticket_comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    author: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    internal: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # a note only HR sees

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SystemLog(Base):
    """One line of the Organization > System Logs screen: a sign-in or sign-out, or something a person did (see services/system_log.py).

    `user_name` is kept as written at the time (for a failed sign-in it is the e-mail that was tried); the employee details shown next to a line are read from the person's
    record when the screen is opened."""

    __tablename__ = "system_logs"
    __table_args__ = (Index("ix_system_logs_user_action", "user_id", "action"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True, nullable=False)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    user_name: Mapped[str] = mapped_column(String(190), default="", nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)  # Login, Logout, Login Failed, Create, Update, Delete, Approve, View
    log_type: Mapped[str] = mapped_column(String(30), index=True, nullable=False)  # LoginLogout, Insert, Update, Delete, View, ReportView, DashboardView
    module: Mapped[str] = mapped_column(String(60), index=True, default="", nullable=False)
    detail: Mapped[str] = mapped_column(String(255), default="", nullable=False)  # "POST /leave-requests"
    ip_address: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    screen_resolution: Mapped[str] = mapped_column(String(20), default="", nullable=False)

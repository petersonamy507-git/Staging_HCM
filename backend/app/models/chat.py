from sqlalchemy import JSON, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class ChatSession(Base, TimestampMixin):
    """The HR Assistant conversation of one login: recent messages, the request being collected and the action waiting for confirmation.

    One row per user; it is replaced by New Chat and deleted once it is older than `chat_retention_hours` (see services/chat_agent.py)."""

    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    state: Mapped[dict] = mapped_column(JSON, nullable=False)

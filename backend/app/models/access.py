from sqlalchemy import JSON, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class RoleTemplate(Base, TimestampMixin):
    """A Role Template whose permissions were set on the Employee Role screen: a template made there, or a built-in one that was edited.
    Built-in templates that were never edited have no row; their permissions come from the built-in table in app.services.access."""

    __tablename__ = "role_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    permissions: Mapped[list] = mapped_column(JSON, nullable=False)  # ["read:employee", ...] or ["*"]
    created_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)


class EmployeePermission(Base, TimestampMixin):
    """What one employee has on top of (granted) or taken from (revoked) the permissions of their Role Template."""

    __tablename__ = "employee_permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), unique=True, index=True, nullable=False)
    granted: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    revoked: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    entities: Mapped[list | None] = mapped_column(JSON)  # the Employee Groups (entities) this login may work with; empty or missing = All Entities (services/scope.py)
    modified_by: Mapped[str] = mapped_column(String(160), default="", nullable=False)

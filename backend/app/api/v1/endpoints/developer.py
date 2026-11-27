"""Organization > Database: the developer's view of every table, with add, change and delete.

Only the hidden developer login (`access.is_developer`) can use it; for everybody else, the super administrator included, these routes answer 404 as if they did not
exist. Table and column names come from the models (`Base.metadata`), never from the request, so nothing typed here reaches the SQL as an identifier. Password hashes
are shown masked and cannot be written. Every write is audited (table, key, the names of the columns changed, never the values).
"""

from __future__ import annotations

import json
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import cast, delete, func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db.base import Base
from app.db.session import get_db
from app.models import User  # noqa: F401 - importing the models fills Base.metadata
from app.services import access, audit

router = APIRouter(prefix="/developer", tags=["developer"])

MAX_PAGE = 200
MASK = "••••••••"


def developer(actor: User = Depends(current_user)) -> User:
    if not access.is_developer(actor):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return actor


def _secret(name: str) -> bool:
    lowered = name.lower()
    return "password" in lowered or lowered == "token" or lowered.endswith("_token") or lowered.endswith("_secret")


def _table(name: str) -> sa.Table:
    table = Base.metadata.tables.get(name)
    if table is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"There is no table {name[:60]!r}.")
    return table


def _show(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str, dict, list)):
        return value
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} bytes>"
    return str(value)


def _columns(table: sa.Table) -> list[dict]:
    return [{
        "name": column.name, "type": str(column.type), "pk": column.primary_key, "nullable": column.nullable,
        "secret": _secret(column.name), "json": isinstance(column.type, sa.JSON), "auto": bool(column.autoincrement is True or (column.primary_key and isinstance(column.type, sa.Integer))),
    } for column in table.columns]


def _coerce(column: sa.Column, value: Any) -> Any:
    """What the screen typed (text, or null) as the value the column holds."""
    kind = column.type
    if value is None:
        if not column.nullable:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{column.name} cannot be empty.")
        return None
    if isinstance(kind, sa.JSON):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except ValueError:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{column.name} must be valid JSON.") from None
        return value
    text = value if isinstance(value, str) else str(value)
    if text == "" and not isinstance(kind, (sa.String, sa.Text)):
        if not column.nullable:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{column.name} cannot be empty.")
        return None
    try:
        if isinstance(kind, sa.Boolean):
            return text.strip().lower() in ("1", "true", "yes", "y")
        if isinstance(kind, sa.Integer):
            return int(text)
        if isinstance(kind, sa.Float):
            return float(text)
        if isinstance(kind, sa.Numeric):
            return Decimal(text)
        if isinstance(kind, sa.DateTime):
            return datetime.fromisoformat(text.strip().replace("T", " "))
        if isinstance(kind, sa.Date):
            return date.fromisoformat(text.strip())
        if isinstance(kind, sa.Time):
            return time.fromisoformat(text.strip())
    except (ValueError, InvalidOperation):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{column.name} does not look like a {str(kind).lower()}.") from None
    return text


def _where(table: sa.Table, key: dict[str, Any]) -> list:
    pk = list(table.primary_key.columns)
    if not pk:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This table has no primary key, so a row cannot be picked out.")
    if {column.name for column in pk} != set(key):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"The key must be {', '.join(column.name for column in pk)}.")
    return [column == _coerce(column, key[column.name]) for column in pk]


def _values(table: sa.Table, values: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, value in values.items():
        column = table.columns.get(name)
        if column is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"There is no column {name[:60]!r}.")
        if _secret(name):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{name} is hidden and cannot be changed here.")
        out[name] = _coerce(column, value)
    return out


class Write(BaseModel):
    key: dict[str, Any] = Field(default_factory=dict)
    values: dict[str, Any] = Field(default_factory=dict)


def _refused(db: Session, error: SQLAlchemyError) -> HTTPException:
    db.rollback()
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"The database refused it: {str(getattr(error, 'orig', error)).splitlines()[0][:300]}")


@router.get("/openapi")
def api_description(request: Request, _: User = Depends(developer)) -> dict:
    """The description of every API route (what /openapi.json gives in development; production serves none). Only the developer can read it."""
    return request.app.openapi()


@router.get("/tables")
def tables(_: User = Depends(developer), db: Session = Depends(get_db)) -> list[dict]:
    """Every table with its columns and how many rows it holds."""
    out = []
    for table in Base.metadata.sorted_tables:
        try:
            rows = db.scalar(select(func.count()).select_from(table)) or 0
        except SQLAlchemyError:  # a table of the models that the database does not have yet (a migration not applied)
            db.rollback()
            rows = None
        out.append({"name": table.name, "columns": len(table.columns), "rows": rows, "keyed": bool(table.primary_key.columns)})
    return out


@router.get("/tables/{name}")
def rows(name: str, page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=MAX_PAGE), q: str = Query("", max_length=100), _: User = Depends(developer), db: Session = Depends(get_db)) -> dict:
    """A page of the table, newest key first; `q` keeps the rows whose text or number columns contain it."""
    table = _table(name)
    stmt = select(table)
    if q.strip():
        wanted = [column for column in table.columns if isinstance(column.type, (sa.String, sa.Text, sa.Integer)) and not _secret(column.name)]
        if wanted:
            stmt = stmt.where(sa.or_(*[func.lower(cast(column, sa.String)).contains(q.strip().lower(), autoescape=True) for column in wanted]))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    pk = list(table.primary_key.columns)
    if pk:
        stmt = stmt.order_by(*[column.desc() for column in pk])
    try:
        found = db.execute(stmt.offset((page - 1) * size).limit(size)).mappings().all()
    except SQLAlchemyError as error:
        raise _refused(db, error) from None
    secret = {column.name for column in table.columns if _secret(column.name)}
    return {
        "name": table.name, "columns": _columns(table), "total": total, "page": page, "size": size,
        "rows": [{name_: (MASK if name_ in secret and value else _show(value)) for name_, value in row.items()} for row in found],
    }


@router.post("/tables/{name}/rows", status_code=status.HTTP_201_CREATED)
def add_row(name: str, body: Write, actor: User = Depends(developer), db: Session = Depends(get_db)) -> dict:
    table = _table(name)
    values = _values(table, body.values)
    try:
        result = db.execute(insert(table).values(**values))
        audit.record(db, actor, "db_insert", "database", table.name, {"key": [_show(value) for value in (result.inserted_primary_key or [])], "columns": sorted(values)})
        db.commit()
    except SQLAlchemyError as error:
        raise _refused(db, error) from None
    return {"detail": "Row added.", "key": [_show(value) for value in (result.inserted_primary_key or [])]}


@router.put("/tables/{name}/rows")
def change_row(name: str, body: Write, actor: User = Depends(developer), db: Session = Depends(get_db)) -> dict:
    table = _table(name)
    where = _where(table, body.key)
    values = _values(table, body.values)
    if not values:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nothing to change.")
    try:
        result = db.execute(update(table).where(*where).values(**values))
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That row is not there any more.")
        audit.record(db, actor, "db_update", "database", table.name, {"key": body.key, "columns": sorted(values)})
        db.commit()
    except SQLAlchemyError as error:
        raise _refused(db, error) from None
    return {"detail": "Row saved."}


@router.post("/tables/{name}/rows/delete")
def delete_row(name: str, body: Write, actor: User = Depends(developer), db: Session = Depends(get_db)) -> dict:
    table = _table(name)
    where = _where(table, body.key)
    try:
        result = db.execute(delete(table).where(*where))
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That row is not there any more.")
        audit.record(db, actor, "db_delete", "database", table.name, {"key": body.key})
        db.commit()
    except SQLAlchemyError as error:
        raise _refused(db, error) from None
    return {"detail": "Row deleted."}

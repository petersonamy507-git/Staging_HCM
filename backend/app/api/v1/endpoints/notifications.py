"""The bell: a signed-in user's own notifications."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db.session import get_db
from app.models import Notification, User
from app.services import notifications as service, scope

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: int
    title: str
    body: str
    kind: str
    screen: str
    ref_id: int | None
    audience: str
    is_read: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class Inbox(BaseModel):
    items: list[NotificationOut]
    unread: int


@router.get("", response_model=Inbox)
def inbox(limit: int = Query(30, ge=1, le=100), actor: User = Depends(current_user), db: Session = Depends(get_db)) -> Inbox:
    mine = select(Notification).where(Notification.user_id == actor.id).order_by(Notification.id.desc())
    if scope.is_limited(actor):  # a login limited to some entities: leave out what is for another entity, then count
        rows = service.visible(db, actor, list(db.scalars(mine)))
        return Inbox(items=[NotificationOut.model_validate(row) for row in rows[:limit]], unread=sum(1 for row in rows if not row.is_read))
    rows = db.scalars(mine.limit(limit)).all()
    unread = db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == actor.id, Notification.is_read.is_(False))) or 0
    return Inbox(items=[NotificationOut.model_validate(row) for row in rows], unread=unread)


@router.post("/read-all")
def read_all(actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, int]:
    result = db.execute(update(Notification).where(Notification.user_id == actor.id, Notification.is_read.is_(False)).values(is_read=True))
    service.prune(db, actor.id)
    db.commit()
    return {"changed": result.rowcount or 0}


@router.post("/{notification_id}/read")
def read_one(notification_id: int, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, bool]:
    row = db.get(Notification, notification_id)
    if not row or row.user_id != actor.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found.")
    row.is_read = True
    db.commit()
    return {"ok": True}


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(notification_id: int, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    row = db.get(Notification, notification_id)
    if not row or row.user_id != actor.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found.")
    db.delete(row)
    db.commit()

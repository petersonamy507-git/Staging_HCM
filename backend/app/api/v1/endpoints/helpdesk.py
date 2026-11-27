"""Help Desk: employees raise issues and concerns, HR answers them; confidential ones are only for HR."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db.session import get_db
from app.models import Employee, Ticket, TicketComment, User
from app.schemas.common import Page
from app.services import access, audit, notifications

router = APIRouter(prefix="/helpdesk", tags=["helpdesk"])

CATEGORIES = ["HR Query", "Payroll / Salary", "Attendance", "Leave", "Employee Data", "Letters / Documents", "Grievance / Complaint", "IT / Equipment", "Other"]
PRIORITIES = ["Low", "Normal", "High", "Urgent"]
STATES = ["Open", "In Progress", "Resolved", "Closed"]
OVERDUE_DAYS = 5  # an issue still open after this long is flagged to HR
MANAGE = "write:ticket"


def _is_hr(user: User) -> bool:
    return access.allows(user, "approve:ticket")


class TicketIn(BaseModel):
    category: str = Field(default="Other", max_length=60)
    subject: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=5000)
    priority: str = "Normal"
    confidential: bool = False


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=3000)
    internal: bool = False


class TicketUpdate(BaseModel):
    status: str | None = None
    priority: str | None = None
    assigned_to_id: int | None = None
    resolution: str | None = Field(default=None, max_length=3000)


class CommentOut(BaseModel):
    id: int
    author: str
    body: str
    internal: bool
    created_at: datetime
    mine: bool


class TicketOut(BaseModel):
    id: int
    ref_no: str
    employee_id: int | None
    employee_name: str
    employee_code: str
    category: str
    subject: str
    description: str
    priority: str
    status: str
    confidential: bool
    assigned_to: str
    assigned_to_id: int | None
    resolution: str
    created_at: datetime
    resolved_at: datetime | None
    age_days: int
    overdue: bool
    comments: list[CommentOut] = []
    mine: bool


def _age(ticket: Ticket) -> int:
    end = ticket.resolved_at or ticket.closed_at or datetime.now()
    return max(0, (end - ticket.created_at).days)


def _out(db: Session, ticket: Ticket, actor: User, with_comments: bool = False) -> TicketOut:
    employee = db.get(Employee, ticket.employee_id) if ticket.employee_id else None
    assignee = db.get(User, ticket.assigned_to_id) if ticket.assigned_to_id else None
    comments: list[CommentOut] = []
    if with_comments:
        for row in db.scalars(select(TicketComment).where(TicketComment.ticket_id == ticket.id).order_by(TicketComment.id)):
            if row.internal and not _is_hr(actor):
                continue
            comments.append(CommentOut(id=row.id, author=row.author, body=row.body, internal=row.internal, created_at=row.created_at, mine=row.user_id == actor.id))
    return TicketOut(
        id=ticket.id, ref_no=ticket.ref_no, employee_id=ticket.employee_id, employee_name=employee.name if employee else "", employee_code=employee.code if employee else "", category=ticket.category,
        subject=ticket.subject, description=ticket.description, priority=ticket.priority, status=ticket.status, confidential=ticket.confidential,
        assigned_to=assignee.full_name if assignee else "", assigned_to_id=ticket.assigned_to_id, resolution=ticket.resolution, created_at=ticket.created_at, resolved_at=ticket.resolved_at,
        age_days=_age(ticket), overdue=ticket.status in ("Open", "In Progress") and _age(ticket) >= OVERDUE_DAYS, comments=comments, mine=ticket.raised_by_id == actor.id,
    )


def _load(db: Session, ticket_id: int, actor: User) -> Ticket:
    ticket = db.get(Ticket, ticket_id)
    if not ticket or not (_is_hr(actor) or ticket.raised_by_id == actor.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Issue not found.")
    return ticket


def _next_ref(db: Session) -> str:
    year = date.today().year
    count = db.scalar(select(func.count()).select_from(Ticket).where(Ticket.ref_no.like(f"HD-{year}-%"))) or 0
    return f"HD-{year}-{count + 1:04d}"


@router.get("/options")
def options(_: User = Depends(current_user)) -> dict[str, list[str]]:
    return {"categories": CATEGORIES, "priorities": PRIORITIES, "states": STATES}


@router.post("/tickets", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
def raise_ticket(body: TicketIn, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> TicketOut:
    if not access.allows(actor, MANAGE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission write:ticket")
    if body.category not in CATEGORIES or body.priority not in PRIORITIES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a category and priority from the lists.")
    confidential = body.confidential or body.category == "Grievance / Complaint"
    ticket = Ticket(
        ref_no=_next_ref(db), employee_id=actor.employee_id, raised_by_id=actor.id, category=body.category, subject=body.subject.strip(), description=body.description.strip(),
        priority=body.priority, confidential=confidential,
    )
    db.add(ticket)
    db.flush()
    notifications.push(db, [u for u in notifications.hr_users(db, ticket.employee_id) if u != actor.id], f"New issue {ticket.ref_no}: {ticket.subject}", f"{actor.full_name} raised a {ticket.priority.lower()} priority {ticket.category} issue.", kind="ticket")
    audit.record(db, actor, "create", "ticket", ticket.id, {"category": ticket.category})
    db.commit()
    return _out(db, ticket, actor, True)


@router.get("/tickets", response_model=Page[TicketOut])
def list_tickets(
    state: str = "", category: str = "", priority: str = "", search: str = "", mine: bool = False, overdue: bool = False, page: int = Query(1, ge=1), size: int = Query(25, ge=1, le=200),
    actor: User = Depends(current_user), db: Session = Depends(get_db),
) -> Page[TicketOut]:
    stmt = select(Ticket).order_by(Ticket.id.desc())
    if not _is_hr(actor) or mine:
        stmt = stmt.where(Ticket.raised_by_id == actor.id)
    if state and state not in ("--ALL--", "ALL"):
        stmt = stmt.where(Ticket.status == state)
    if category and category not in ("--ALL--", "ALL"):
        stmt = stmt.where(Ticket.category == category)
    if priority and priority not in ("--ALL--", "ALL"):
        stmt = stmt.where(Ticket.priority == priority)
    if search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(Ticket.subject.like(like), Ticket.ref_no.like(like), Ticket.description.like(like)))
    if not overdue:  # the database pages: only the tickets of this page are loaded, however many there are
        total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
        rows = db.scalars(stmt.offset((page - 1) * size).limit(size))
        return Page(items=[_out(db, ticket, actor) for ticket in rows], total=total, page=page, size=size)
    items = [item for item in (_out(db, ticket, actor) for ticket in db.scalars(stmt)) if item.overdue]  # "overdue" is worked out from each ticket's dates, so this view reads them all
    chunk = items[(page - 1) * size: page * size]
    return Page(items=chunk, total=len(items), page=page, size=size)


@router.get("/summary")
def summary(actor: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    if not _is_hr(actor):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission approve:ticket")
    tickets = list(db.scalars(select(Ticket)))
    counts = {state: sum(1 for ticket in tickets if ticket.status == state) for state in STATES}
    done = [(ticket.resolved_at - ticket.created_at).total_seconds() / 86400 for ticket in tickets if ticket.resolved_at]
    return {
        "counts": counts, "overdue": sum(1 for ticket in tickets if ticket.status in ("Open", "In Progress") and _age(ticket) >= OVERDUE_DAYS),
        "average_days_to_resolve": round(sum(done) / len(done), 1) if done else 0, "total": len(tickets),
    }


@router.get("/tickets/{ticket_id}", response_model=TicketOut)
def get_ticket(ticket_id: int, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> TicketOut:
    return _out(db, _load(db, ticket_id, actor), actor, True)


@router.post("/tickets/{ticket_id}/comments", response_model=TicketOut)
def comment(ticket_id: int, body: CommentIn, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> TicketOut:
    ticket = _load(db, ticket_id, actor)
    if ticket.status == "Closed":
        raise HTTPException(status.HTTP_409_CONFLICT, "This issue is closed. Reopen it to add a comment.")
    internal = body.internal and _is_hr(actor)
    db.add(TicketComment(ticket_id=ticket.id, user_id=actor.id, author=actor.full_name, body=body.body.strip(), internal=internal))
    if _is_hr(actor) and ticket.status == "Open":
        ticket.status = "In Progress"
    if not internal:
        others = [ticket.raised_by_id] if ticket.raised_by_id != actor.id else notifications.hr_users(db, ticket.employee_id)
        notifications.push(db, [u for u in others if u != actor.id], f"New reply on {ticket.ref_no}", f"{actor.full_name}: {body.body.strip()[:120]}", kind="ticket")
    db.commit()
    return _out(db, ticket, actor, True)


@router.patch("/tickets/{ticket_id}", response_model=TicketOut)
def update_ticket(ticket_id: int, body: TicketUpdate, actor: User = Depends(current_user), db: Session = Depends(get_db)) -> TicketOut:
    ticket = _load(db, ticket_id, actor)
    hr = _is_hr(actor)
    before = ticket.status
    if body.status is not None:
        if body.status not in STATES:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown status.")
        if not hr and not (body.status in ("Closed", "Open") and ticket.status in ("Resolved", "Closed")):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can close an issue once it is resolved, or reopen it.")
        if body.status == "Resolved" and not (body.resolution or ticket.resolution).strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Write how the issue was resolved first.")
        ticket.status = body.status
        ticket.resolved_at = datetime.now() if body.status == "Resolved" else (None if body.status == "Open" else ticket.resolved_at)
        ticket.closed_at = datetime.now() if body.status == "Closed" else None
    if hr:
        if body.priority is not None:
            if body.priority not in PRIORITIES:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown priority.")
            ticket.priority = body.priority
        if body.assigned_to_id is not None:
            if body.assigned_to_id and not db.get(User, body.assigned_to_id):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That user does not exist.")
            ticket.assigned_to_id = body.assigned_to_id or None
        if body.resolution is not None:
            ticket.resolution = body.resolution.strip()
    if ticket.status != before:
        notifications.push(db, [ticket.raised_by_id] if hr else notifications.hr_users(db, ticket.employee_id), f"{ticket.ref_no} is now {ticket.status}", ticket.subject, kind="ticket")
    audit.record(db, actor, "update", "ticket", ticket.id, {"status": ticket.status})
    db.commit()
    return _out(db, ticket, actor, True)

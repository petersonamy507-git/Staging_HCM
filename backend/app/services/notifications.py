"""In-app notifications: who hears about what.

* a new request   -> the approver of its first level (or every parallel approver); HR when there is no route
* a decision      -> the person who asked (and the employee it is for), plus the next approver when the route moves on
* an announcement -> every active login (those of the poster's entities when the poster is limited to some)
* a payslip       -> the employee, once it is approved or disbursed

An employee hears only about what is theirs. HR hears only about the employees of its own entities (Entity Rights, `services/scope.py`): a message
"to HR" goes to the HR logins with All Entities and to those whose entities hold the employee's group, never to the HR of another entity.
"""

from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import ALL_ROLES, role_allows
from app.models import Employee, EmployeePermission, ListRecord, Notification, User
from app.services import mailer, scope

KEEP_PER_USER = 200


def label(screen: str) -> str:
    return screen.replace("-", " ").strip().title()


def push(db: Session, user_ids: Iterable[int], title: str, body: str = "", *, kind: str = "info", screen: str = "", ref_id: int | None = None, audience: str = "requester", email: bool = True) -> int:
    ids = {int(i) for i in user_ids if i}
    for user_id in ids:
        db.add(Notification(user_id=user_id, title=title[:200], body=body[:500], kind=kind, screen=screen[:80], ref_id=ref_id, audience=audience))
    if ids and email and mailer.enabled(db):
        for email in db.scalars(select(User.email).where(User.id.in_(ids), User.is_active.is_(True))):
            mailer.queue(db, email, title, body)
    return len(ids)


def _as_id(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def hr_users(db: Session, employee_id: Any = None) -> list[int]:
    """The HR logins that hear about this employee: those with All Entities, and those whose entities hold the employee's group.

    Without an employee (a ticket raised by a login that is nobody's employee record) every HR login hears.
    """
    roles = [role for role in ALL_ROLES if role_allows(role, "approve:request")]
    logins = db.execute(select(User.id, User.employee_id).where(User.is_active.is_(True), User.role.in_(roles))).all()
    about = _as_id(employee_id)
    if about is None:
        return [user_id for user_id, _ in logins]
    group = db.execute(select(Employee.__table__.c.employee_group).where(Employee.__table__.c.id == about)).scalar()  # a Core select: not narrowed by the actor's own entities
    own = {employee for _, employee in logins if employee}
    limits = dict(db.execute(select(EmployeePermission.employee_id, EmployeePermission.entities).where(EmployeePermission.employee_id.in_(own))).all()) if own else {}
    heard = []
    for user_id, employee in logins:
        entities = [str(item) for item in (limits.get(employee) or []) if str(item).strip()]
        if not entities or employee == about or (group and group in entities):
            heard.append(user_id)
    return heard


def within(db: Session, actor: User, user_ids: Iterable[int]) -> list[int]:
    """The logins a limited sender may reach: those of the employees in its entities (everybody for a sender with All Entities)."""
    ids = list(user_ids)
    if not scope.is_limited(actor):
        return ids
    return list(db.scalars(select(User.id).where(User.id.in_(ids), User.employee_id.in_(actor.entity_ids)))) if ids else []


def users_of_employees(db: Session, employee_ids: Iterable[Any]) -> list[int]:
    wanted = {int(i) for i in employee_ids if i not in (None, "")}
    return list(db.scalars(select(User.id).where(User.is_active.is_(True), User.employee_id.in_(wanted)))) if wanted else []


def _approvers(db: Session, data: dict[str, Any]) -> list[int]:
    route = [step for step in data.get("route") or [] if isinstance(step, dict)]
    level = data.get("level", 0)
    chosen = route if data.get("parallel") else route[level:level + 1] if isinstance(level, int) else []
    found = users_of_employees(db, [step.get("employeeId") for step in chosen])
    return found or hr_users(db, data.get("employeeId"))  # a level nobody can fill falls to the HR of the employee's entity, which can decide out of turn


def request_created(db: Session, screen: str, request_id: int, data: dict[str, Any], actor: User) -> None:
    if data.get("status") != "Pending":
        return
    who = data.get("employee") or actor.full_name
    to = [user for user in _approvers(db, data) if user != actor.id]
    push(db, to, f"New {label(screen)} to approve", f"{who} is waiting for your decision.", kind="request", screen=screen, ref_id=request_id, audience="approver")


def request_decided(db: Session, screen: str, request_id: int, data: dict[str, Any], actor: User, outcome: str, remark: str = "") -> None:
    if outcome == "Pending":  # a middle level approved: the next approver is up
        push(db, [u for u in _approvers(db, data) if u != actor.id], f"New {label(screen)} to approve",
             f"{data.get('employee') or 'An employee'} is waiting for your decision.", kind="request", screen=screen, ref_id=request_id, audience="approver")
        return
    people = {data.get("requesterId"), *users_of_employees(db, [data.get("employeeId")])} - {None, actor.id}
    verb = {"Forcefully Approved": "approved", "Approved": "approved", "Rejected": "rejected", "Cancelled": "cancelled"}.get(outcome, outcome.lower())
    body = f"By {actor.full_name}." + (f" Reason: {remark}" if remark else "")
    push(db, people, f"Your {label(screen)} was {verb}", body, kind="decision", screen=screen, ref_id=request_id, audience="requester")


def announced(db: Session, title: str, actor: User) -> None:
    everybody = db.scalars(select(User.id).where(User.is_active.is_(True)))
    push(db, within(db, actor, everybody), f"Announcement: {title}", f"Posted by {actor.full_name}.", kind="announcement")


def visible(db: Session, user: User, rows: list[Notification]) -> list[Notification]:
    """What the bell shows: a login limited to some entities does not see a request to approve that is for somebody outside them.

    New messages are already sent to the right entity (`hr_users`); this hides the ones sent before, and the ones left behind when the login's entities change.
    """
    if not scope.is_limited(user):
        return rows
    wanted = {row.ref_id for row in rows if row.audience == "approver" and row.ref_id}
    requests = {record.id: record.cells for record in db.scalars(select(ListRecord).where(ListRecord.id.in_(wanted)))} if wanted else {}

    def shown(row: Notification) -> bool:
        if row.audience != "approver" or not row.ref_id:
            return True
        cells = requests.get(row.ref_id)
        data = cells[0] if cells and isinstance(cells[0], dict) else {}
        return scope.visible_request(user, data)

    return [row for row in rows if shown(row)]


def payslip(db: Session, employee_id: int, period: str, what: str) -> None:
    push(db, users_of_employees(db, [employee_id]), f"Your payslip for {period} was {what}", "", kind="payslip")


def prune(db: Session, user_id: int) -> None:
    """Keep each person's newest KEEP_PER_USER notifications."""
    old = list(db.scalars(select(Notification.id).where(Notification.user_id == user_id).order_by(Notification.id.desc()).offset(KEEP_PER_USER)))
    if old:
        for row in db.scalars(select(Notification).where(Notification.id.in_(old))):
            db.delete(row)

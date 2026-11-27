"""HR Assistant, the only pages it can point to.

Every target is a real page of the app (``docs/17-routes.md``) that an ordinary employee can open. A target is offered only when the signed-in login
could open it (the same rule as ``canOpen`` in ``src/lib/access.ts``); the browser checks it again before drawing the button. The model never
supplies a path: it can only name a key from ``TARGETS``.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models import User
from app.schemas.chat import NavigationBlock
from app.services import access


@dataclass(frozen=True)
class Target:
    key: str
    label: str  # the button text
    path: str
    needs: tuple[str, ...] = ()  # permissions the page itself reads; all are required
    hr_side: bool = False  # a page ordinary employees cannot open (mirrors `manages` in src/lib/access.ts)
    about: str = ""  # one sentence on where the thing is on that page


TARGETS: dict[str, Target] = {t.key: t for t in (
    Target("attendance", "Open My Attendance", "/", ("read:attendance",), about="Your attendance (monthly chart, totals and missing days) is on the ESS Dashboard, under Attendance Summary."),  # the ESS dashboard: calendar, monthly totals and missing days
    Target("attendance_request", "Open Attendance Request", "/attendance/request", ("read:request",)),
    Target("absence_request", "Open Exemption Request", "/attendance/ExemptionRequest", ("read:request",)),
    Target("leave_request", "Open Leave Request", "/leave/request", ("read:request", "read:leave")),
    Target("profile", "Open My Profile", "/", ("read:employee",), about="Your profile card and My Info are at the top of the ESS Dashboard."),  # the ESS dashboard: profile card
    Target("holidays", "Open Gazetted Holidays", "/organization/gazettedHolidays", hr_side=True),
    Target("letters", "Open My Letters", "/letters/my", ("read:letter",)),
    Target("help_desk", "Open Help Desk", "/helpdesk/raise", ("read:ticket",)),
)}


def _manages_organization(user: User) -> bool:
    return access.allows(user, "approve:request") or access.allows(user, "approve:record") or access.allows(user, "write:record")


def available(user: User, key: str) -> Target | None:
    """The target if this login may open it, else None. Unknown keys give None."""
    target = TARGETS.get(key)
    if target is None:
        return None
    if target.hr_side and not _manages_organization(user):
        return None
    if not all(access.allows(user, permission) for permission in target.needs):
        return None
    return target


def block(user: User, key: str, label: str | None = None) -> NavigationBlock | None:
    target = available(user, key)
    return NavigationBlock(key=target.key, label=label or target.label, path=target.path) if target else None

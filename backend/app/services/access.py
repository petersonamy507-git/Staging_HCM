"""From an employee's Role Template, and their own permissions, to what their login may do.

The Role Template (Employee > Employee Role) is a set of permissions. The built-in templates have the permissions of the login role they
stand for (SystemAdmin is everything, the HR templates are HR, AccountsHead is Finance, the rest are an ordinary employee). A super
administrator (or anybody who has write:access) can change a template's permissions, make new templates, and grant or take away single
permissions for one employee. A template that was never edited has no row in the database and keeps its built-in permissions.

``permissions_of`` is what the API enforces and what the app is told at sign in. The login role (users.role) follows it, so the few places
that still read the role stay right.
"""

from __future__ import annotations

from sqlalchemy import event, func, inspect, select
from sqlalchemy.orm import Session

from app.core.permissions import ALL_PERMISSIONS, COMPLETE_NO_ORGANIZATION_EDIT, EMPLOYEE, FINANCE, HR_ADMIN, HR_MANAGER, ROLE_PERMISSIONS, SUPER_ADMIN, SYSTEM_DEVELOPER, clean_permissions
from app.models import Employee, EmployeePermission, RoleTemplate, User

ROLE_OF_TEMPLATE = {
    "systemadmin": SUPER_ADMIN,
    "system administrator(full access)": SUPER_ADMIN,
    "hrentitycordinator": HR_ADMIN,
    "firstlinehr": HR_ADMIN,
    "hr manager(limited access)": HR_ADMIN,
    "hr managers(limited access)": HR_ADMIN,
    "accountshead": FINANCE,
}

# The templates of the original system, in the order its screens list them. The first eight can be edited there; the last four are fixed.
BUILT_IN = [
    "Manager", "User", "SystemAdmin", "HREntityCordinator", "ADMIN", "FirstlineHR", "AccountsHead", "ENTITYHEAD",
    "System Administrator(Full Access)", "Subordinate Reporting to a Manager(Limited Access)", "Manager(Limited Access)", "HR Manager(Limited Access)",
    "Complete but no Organization Edit rights",
]
# Built-in templates that are not the permissions of a login role: their own set, until somebody edits them on the Employee Role screen.
OWN_PERMISSIONS = {"complete but no organization edit rights": COMPLETE_NO_ORGANIZATION_EDIT, "hr manager(limited access)": HR_MANAGER, "hr managers(limited access)": HR_MANAGER}
# Full access cannot be edited: it is "everything", and an edit could lock the last administrator out.
FIXED = {"systemadmin", "system administrator(full access)"}


def role_for(template: str | None) -> str:
    return ROLE_OF_TEMPLATE.get((template or "").strip().lower(), EMPLOYEE)


def is_fixed(template: str | None) -> bool:
    return (template or "").strip().lower() in FIXED


def role_from_permissions(permissions: set[str]) -> str:
    """The login role that matches a set of permissions: everything is a super administrator, HR work is HR, payroll approval is Finance."""
    if "*" in permissions or set(ALL_PERMISSIONS) <= permissions:
        return SUPER_ADMIN
    if {"approve:request", "write:employee"} <= permissions:
        return HR_ADMIN
    if "approve:payroll" in permissions:
        return FINANCE
    return EMPLOYEE


def default_permissions(template: str | None) -> set[str]:
    own = OWN_PERMISSIONS.get((template or "").strip().lower())
    return set(own) if own is not None else set(ROLE_PERMISSIONS[role_for(template)])


def stored_template(db: Session, name: str | None) -> RoleTemplate | None:
    if not (name or "").strip():
        return None
    return db.scalar(select(RoleTemplate).where(func.lower(RoleTemplate.name) == name.strip().lower()))


def template_permissions(db: Session, name: str | None) -> set[str]:
    row = stored_template(db, name)
    return set(row.permissions) if row else default_permissions(name)


def overrides_of(db: Session, employee_id: int) -> tuple[set[str], set[str]]:
    row = db.scalar(select(EmployeePermission).where(EmployeePermission.employee_id == employee_id))
    return (set(row.granted or []), set(row.revoked or [])) if row else (set(), set())


def _apply(base: set[str], granted: set[str], revoked: set[str]) -> set[str]:
    if not granted and not revoked:
        return set(base)
    expanded = set(ALL_PERMISSIONS) if "*" in base else set(base)
    return (expanded | granted) - revoked


def effective_for_employee(db: Session, employee: Employee) -> set[str]:
    """What the employee's template gives, with their own grants and revocations."""
    granted, revoked = overrides_of(db, employee.id)
    return _apply(template_permissions(db, employee.role_name), granted, revoked)


def permissions_of(db: Session, user: User) -> set[str]:
    """What this login may do. A login with a template that was edited (or a person with their own permissions) follows those; every other login keeps the permissions of its role."""
    employee = db.get(Employee, user.employee_id) if user.employee_id else None
    base = set(ROLE_PERMISSIONS.get(user.role, set()))
    if employee is None:
        return base
    stored = stored_template(db, employee.role_name)
    if stored is not None:
        base = set(stored.permissions)
    elif (employee.role_name or "").strip().lower() in OWN_PERMISSIONS:
        base = default_permissions(employee.role_name)
    granted, revoked = overrides_of(db, employee.id)
    return _apply(base, granted, revoked)


def is_developer(user: User | None) -> bool:
    """The hidden developer login. Not a permission: the super administrator holds "*" too, and the developer's screens, logins and log lines must stay out of the
    administrator's sight, so this is the one place the login role itself decides (decision 65)."""
    return user is not None and user.role == SYSTEM_DEVELOPER


def allows(user: User, permission: str) -> bool:
    """Whether the signed-in login has a permission. ``current_user`` works the permissions out once per request and keeps them on the login."""
    granted = getattr(user, "effective", None)
    if granted is None:
        granted = ROLE_PERMISSIONS.get(user.role, set())
    return "*" in granted or permission in granted


def may_hand_out(user: User, permissions: set[str]) -> bool:
    """Somebody can give only the permissions they have themselves (full access can give anything), so managing roles never becomes a way up."""
    held = getattr(user, "effective", None) or ROLE_PERMISSIONS.get(user.role, set())
    return "*" in held or ("*" not in permissions and permissions <= held)


def can(db: Session, user: User, permission: str) -> bool:
    granted = permissions_of(db, user)
    return "*" in granted or permission in granted


def sync_login_role(db: Session, employee: Employee) -> list[str]:
    """Give the logins of this employee the role their permissions stand for; returns the emails that changed."""
    wanted = role_from_permissions(effective_for_employee(db, employee))
    changed = []
    for user in db.scalars(select(User).where(User.employee_id == employee.id)):
        if user.role != wanted:
            user.role = wanted
            changed.append(user.email)
    return changed


def default_login_password(employee: Employee) -> str:
    """The starting password for the login of an employee on the User role ("" = none: other roles set their own through a setup link)."""
    from app.core.config import get_settings
    return get_settings().default_user_password if (employee.role_name or "").strip().lower() == "user" else ""


def ensure_default_login(db: Session, employee: Employee) -> User | None:
    """Create the login of a User-role employee that has none, with the default password; returns it, or None when nothing was created (no
    official email, another account holds that email, the employee already has a login, or the default is switched off). Never changes an existing login."""
    from app.core.security import hash_password
    password, email = default_login_password(employee), (employee.username or "").strip().lower()
    if not password or "@" not in email:
        return None
    if db.scalar(select(User.id).where(User.employee_id == employee.id)) or db.scalar(select(User.id).where(User.email == email)):
        return None
    user = User(email=email, full_name=employee.name, role=EMPLOYEE, employee_id=employee.id, password_hash=hash_password(password), is_active=True)
    db.add(user)
    db.flush()
    return user


def employees_on(db: Session, template: str) -> list[Employee]:
    return list(db.scalars(select(Employee).where(func.lower(Employee.role_name) == template.strip().lower())))


def template_names(db: Session) -> list[str]:
    """Every template: the built-in ones, those made on the Employee Role screen, and the older ones saved as plain records."""
    from app.models import ListRecord

    names = list(BUILT_IN)
    seen = {name.lower() for name in names}
    extra = [row.name for row in db.scalars(select(RoleTemplate).order_by(RoleTemplate.name))]
    extra += [str(row.cells[0]) for row in db.scalars(select(ListRecord).where(ListRecord.screen == "RoleTemplates", ListRecord.is_deleted.is_(False))) if isinstance(row.cells, list) and row.cells and row.cells[0]]
    for name in extra:
        if name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names


def clean(values) -> list[str]:
    return clean_permissions(values)


@event.listens_for(Session, "before_flush")
def _login_follows_the_employee(session: Session, _context, _instances) -> None:
    """Whatever changes an employee's name or User Name (Edit Employee, an upload, a request) reaches their login in the same save, so they sign in with the address shown on the profile.

    The login's display name always follows. Its email follows the User Name for an ordinary employee login; a login with more access (HR, finance, administrators) is moved only by the
    guarded paths that check who is asking (`org._sync_login`), so an upload or an edit cannot point a powerful login at another mailbox. An address another login already uses is left alone."""
    for employee in [item for item in session.dirty if isinstance(item, Employee)]:
        state = inspect(employee)
        name_changed, email_changed = state.attrs.name.history.has_changes(), state.attrs.username.history.has_changes()
        if not (name_changed or email_changed) or employee.id is None:
            continue
        with session.no_autoflush:
            for user in session.scalars(select(User).where(User.employee_id == employee.id)):
                if name_changed and employee.name and user.full_name != employee.name:
                    user.full_name = employee.name
                email = (employee.username or "").strip().lower()
                if email_changed and "@" in email and user.email != email and user.role == EMPLOYEE:
                    if session.scalar(select(User.id).where(User.email == email, User.id != user.id)) is None:
                        user.email = email

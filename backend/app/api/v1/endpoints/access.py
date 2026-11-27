"""Roles and permissions: the permission catalog, the Role Templates and what each of them (and each employee) may do.

Anybody who works in HR may look. Somebody with write:access (a super administrator, or a template given that permission) may create templates,
change their permissions and give a person permissions of their own.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.permissions import ALL_PERMISSIONS, GROUPS, VERBS, clean_permissions
from app.db.session import get_db
from app.models import Employee, EmployeePermission, RoleTemplate, User
from app.services import access, audit, scope

router = APIRouter(prefix="/access", tags=["access"])


def _viewer(actor: User = Depends(current_user)) -> User:
    if not (access.allows(actor, "read:access") or access.allows(actor, "approve:request")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission read:access")
    return actor


def _manager(actor: User = Depends(current_user)) -> User:
    if not access.allows(actor, "write:access"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission write:access")
    return actor


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    clone_of: str = ""


class PermissionsIn(BaseModel):
    permissions: list[str] = Field(default_factory=list, max_length=80)


class EntitiesIn(BaseModel):
    entities: list[str] = Field(default_factory=list, max_length=60)  # empty = All Entities


class EmployeeAccessIn(BaseModel):
    granted: list[str] = Field(default_factory=list, max_length=80)
    revoked: list[str] = Field(default_factory=list, max_length=80)


def _template_out(db: Session, name: str, counts: dict[str, int]) -> dict:
    stored = access.stored_template(db, name)
    return {
        "name": name,
        "built_in": name in access.BUILT_IN,
        "fixed": access.is_fixed(name),
        "customised": stored is not None,
        "permissions": sorted(access.template_permissions(db, name)),
        "employees": counts.get(name.lower(), 0),
    }


def _counts(db: Session) -> dict[str, int]:
    return {(name or "").lower(): total for name, total in db.execute(select(Employee.role_name, func.count()).group_by(Employee.role_name))}


def _holds_access(permissions: set[str]) -> bool:
    return "*" in permissions or "write:access" in permissions


def _sync_template_logins(db: Session, name: str, actor: User) -> int:
    changed = 0
    for employee in access.employees_on(db, name):
        for email in access.sync_login_role(db, employee):
            audit.record(db, actor, "update", "user", email, {"because": f"permissions of role template {name} changed"})
            changed += 1
    return changed


@router.get("/catalog")
def catalog(_: User = Depends(_viewer)) -> dict:
    return {
        "verbs": [{"verb": verb, "label": label} for verb, label in VERBS],
        "groups": [{"name": group, "resources": [{"key": key, "label": label, "about": about} for key, label, about in resources]} for group, resources in GROUPS],
        "permissions": list(ALL_PERMISSIONS),
    }


@router.get("/templates")
def templates(_: User = Depends(_viewer), db: Session = Depends(get_db)) -> list[dict]:
    counts = _counts(db)
    return [_template_out(db, name, counts) for name in access.template_names(db)]


@router.post("/templates", status_code=status.HTTP_201_CREATED)
def create_template(body: TemplateIn, actor: User = Depends(_manager), db: Session = Depends(get_db)) -> dict:
    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give the template a title.")
    if name.lower() in {existing.lower() for existing in access.template_names(db)}:
        raise HTTPException(status.HTTP_409_CONFLICT, "A template with this title already exists.")
    source = body.clone_of.strip()
    if source and source.lower() not in {existing.lower() for existing in access.template_names(db)}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The template to clone from does not exist.")
    permissions = clean_permissions(access.template_permissions(db, source)) if source else []
    if not access.may_hand_out(actor, set(permissions)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only clone a template whose permissions you have yourself.")
    db.add(RoleTemplate(name=name, permissions=permissions, created_by=actor.full_name, modified_by=actor.full_name))
    audit.record(db, actor, "create", "role_template", name, {"cloned_from": source or None, "permissions": permissions})
    db.commit()
    return _template_out(db, name, _counts(db))


@router.put("/templates/{name}")
def set_template_permissions(name: str, body: PermissionsIn, actor: User = Depends(_manager), db: Session = Depends(get_db)) -> dict:
    known = {existing.lower(): existing for existing in access.template_names(db)}
    if name.lower() not in known:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role template not found.")
    name = known[name.lower()]
    if access.is_fixed(name):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Full access cannot be edited.")
    permissions = clean_permissions(body.permissions)
    added = set(permissions) - access.template_permissions(db, name)
    if not access.may_hand_out(actor, added):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only give permissions you have yourself.")
    me = db.get(Employee, actor.employee_id) if actor.employee_id else None
    if me is not None and (me.role_name or "").lower() == name.lower():
        granted, revoked = access.overrides_of(db, me.id)
        if not _holds_access(access._apply(set(permissions), granted, revoked)):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You use this template: removing roles and permissions from it would lock you out of this screen.")
    row = access.stored_template(db, name)
    if row is None:
        db.add(RoleTemplate(name=name, permissions=permissions, created_by=actor.full_name, modified_by=actor.full_name))
    else:
        row.permissions, row.modified_by = permissions, actor.full_name
    db.flush()
    changed = _sync_template_logins(db, name, actor)
    audit.record(db, actor, "update", "role_template", name, {"permissions": permissions, "logins_changed": changed})
    db.commit()
    return _template_out(db, name, _counts(db))


@router.delete("/templates/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_template(name: str, actor: User = Depends(_manager), db: Session = Depends(get_db)) -> None:
    """A template made on this screen is deleted (while nobody uses it); a built-in one goes back to its built-in permissions."""
    row = access.stored_template(db, name)
    builtin = name.lower() in {item.lower() for item in access.BUILT_IN}
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nothing to reset or delete.")
    if not builtin and access.employees_on(db, name):
        raise HTTPException(status.HTTP_409_CONFLICT, "Employees still have this template. Give them another one first.")
    db.delete(row)
    db.flush()
    _sync_template_logins(db, name, actor)
    audit.record(db, actor, "reset" if builtin else "delete", "role_template", name)
    db.commit()


def _employee_view(db: Session, employee: Employee) -> dict:
    granted, revoked = access.overrides_of(db, employee.id)
    template = sorted(access.template_permissions(db, employee.role_name))
    effective = access.effective_for_employee(db, employee)
    logins = list(db.scalars(select(User).where(User.employee_id == employee.id)))
    return {
        "employee_id": employee.id,
        "name": employee.name,
        "code": employee.code,
        "template": employee.role_name,
        "template_permissions": template,
        "granted": sorted(granted),
        "revoked": sorted(revoked),
        "entities": scope.entities_of(db, employee.id) or [],  # empty = All Entities
        "effective": sorted(effective),
        "login_role": logins[0].role if logins else None,
        "has_login": bool(logins),
        # the login may still be on the permissions of an older role (an imported template that was never applied)
        "in_sync": all(access.permissions_of(db, login) == effective or ("*" in effective and "*" in access.permissions_of(db, login)) for login in logins),
    }


@router.get("/employees/{employee_id}")
def employee_access(employee_id: int, _: User = Depends(_viewer), db: Session = Depends(get_db)) -> dict:
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    return _employee_view(db, employee)


@router.put("/employees/{employee_id}")
def set_employee_access(employee_id: int, body: EmployeeAccessIn, actor: User = Depends(_manager), db: Session = Depends(get_db)) -> dict:
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    template = access.template_permissions(db, employee.role_name)
    wanted = set(clean_permissions(body.granted)), set(clean_permissions(body.revoked))
    expanded = set(ALL_PERMISSIONS) if "*" in template else template
    granted = {p for p in wanted[0] if p != "*" and p not in expanded}  # only what the template does not give already
    revoked = {p for p in wanted[1] if p != "*" and p in expanded}  # only what the template does give
    if not access.may_hand_out(actor, granted):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only give permissions you have yourself.")
    if actor.employee_id == employee.id and not _holds_access(access._apply(template, granted, revoked)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You cannot take roles and permissions away from yourself.")
    row = db.scalar(select(EmployeePermission).where(EmployeePermission.employee_id == employee.id))
    if not granted and not revoked and not (row and row.entities):
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(EmployeePermission(employee_id=employee.id, granted=sorted(granted), revoked=sorted(revoked), modified_by=actor.full_name))
    else:
        row.granted, row.revoked, row.modified_by = sorted(granted), sorted(revoked), actor.full_name
    db.flush()
    for email in access.sync_login_role(db, employee):
        audit.record(db, actor, "update", "user", email, {"because": f"own permissions of {employee.code} changed"})
    audit.record(db, actor, "update", "employee_permissions", employee.id, {"granted": sorted(granted), "revoked": sorted(revoked)})
    db.commit()
    return _employee_view(db, employee)


def _entity_options(db: Session, actor: User) -> list[str]:
    """The entities (Employee Groups) that exist; somebody limited to some entities can only pick among theirs."""
    table = Employee.__table__.c
    found = sorted({row[0] for row in db.execute(select(table.employee_group).where(table.employee_group != "")) if row[0]})
    return [name for name in found if scope.covers_group(actor, name)]


@router.get("/entities")
def entity_options(actor: User = Depends(_viewer), db: Session = Depends(get_db)) -> dict:
    return {"entities": _entity_options(db, actor), "all_allowed": not scope.is_limited(actor)}


@router.put("/employees/{employee_id}/entities")
def set_employee_entities(employee_id: int, body: EntitiesIn, actor: User = Depends(_manager), db: Session = Depends(get_db)) -> dict:
    """Entity Rights: the entities (Employee Groups) this person's login may see and work with in full; none chosen = All Entities."""
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    options = _entity_options(db, actor)
    wanted = sorted({name.strip() for name in body.entities if name.strip()})
    unknown = [name for name in wanted if name not in options]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Not an entity you can give: {', '.join(unknown[:3])}.")
    if scope.is_limited(actor) and not wanted:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only give the entities you have yourself, not All Entities.")
    row = db.scalar(select(EmployeePermission).where(EmployeePermission.employee_id == employee.id))
    if row is None and wanted:
        db.add(EmployeePermission(employee_id=employee.id, granted=[], revoked=[], entities=wanted, modified_by=actor.full_name))
    elif row is not None:
        row.entities, row.modified_by = wanted or None, actor.full_name
        if not row.granted and not row.revoked and not wanted:
            db.delete(row)
    audit.record(db, actor, "update", "employee_entities", employee.id, {"entities": wanted or "All Entities"})
    db.commit()
    return _employee_view(db, employee)


@router.post("/employees/{employee_id}/apply")
def apply_to_login(employee_id: int, actor: User = Depends(_manager), db: Session = Depends(get_db)) -> dict:
    """Bring the employee's login in line with their template: for an employee imported with a template that was never applied to the login."""
    employee = db.get(Employee, employee_id)
    if not employee:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Employee not found.")
    if not access.may_hand_out(actor, access.effective_for_employee(db, employee)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only give permissions you have yourself.")
    for email in access.sync_login_role(db, employee):
        audit.record(db, actor, "update", "user", email, {"because": f"role template {employee.role_name} applied"})
    db.commit()
    return _employee_view(db, employee)

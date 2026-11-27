import re
import unicodedata
from itertools import count

from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.admin.services.common import commit, selected_records
from app.models import Permission, Role
from app.permissions.policies import SYSTEM_ROLES, can_admin, is_super_admin, permission_names


def authorize_role(actor, permission, role=None):
    if not can_admin(actor, permission, role):
        raise HTTPException(403, "You do not have permission to manage this role")


async def create_role_record(db, values):
    normalized = unicodedata.normalize("NFKD", values["display_name"])
    ascii_name = normalized.encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "_", ascii_name).strip("_") or "role"
    if not base[0].isalpha():
        base = f"role_{base}"
    dialect = db.get_bind().dialect.name
    if dialect not in {"postgresql", "sqlite"}:
        raise ValueError("Role creation supports PostgreSQL and SQLite")
    insert = postgres_insert if dialect == "postgresql" else sqlite_insert
    for number in count(1):
        suffix = f"_{number}" if number > 1 else ""
        key = base[: 50 - len(suffix)].rstrip("_") + suffix
        if key in SYSTEM_ROLES:
            continue
        # The unique index also handles simultaneous requests for the same name.
        role_id = await db.scalar(
            insert(Role)
            .values(**values, name=key)
            .on_conflict_do_nothing(index_elements=[Role.name])
            .returning(Role.id)
        )
        if role_id is not None:
            return await db.get(Role, role_id)


async def save_role(db, actor, payload, role=None):
    authorize_role(actor, "roles:update" if role else "roles:create", role)
    if role is not None and role.name == "super_admin" and not payload.is_active:
        raise HTTPException(400, "The super admin role must stay active")
    if payload.is_default and (role is None or role.name != "student"):
        raise HTTPException(400, "Only the student role may be the default")
    permissions = await selected_records(db, Permission, payload.permission_ids)
    if not is_super_admin(actor):
        existing = {grant.id for grant in role.permissions} if role else set()
        if role is not None and not role.is_active and payload.is_active:
            existing = set()
        available = permission_names(actor)
        if any(grant.id not in existing and grant.name not in available for grant in permissions):
            raise HTTPException(403, "Only a super admin may grant permissions you do not have")
    values = payload.model_dump(exclude={"permission_ids"})
    if role is None:
        role = await create_role_record(db, values)
    else:
        for name, value in values.items():
            setattr(role, name, value)
    role.permissions = permissions
    await commit(db)
    return role


async def delete_role(db, actor, role):
    authorize_role(actor, "roles:delete", role)
    if role.name in SYSTEM_ROLES:
        raise HTTPException(400, "Built-in roles cannot be deleted")
    await db.delete(role)
    await commit(db)

from fastapi import HTTPException

from app.admin.services.common import commit
from app.models import Permission
from app.permissions.policies import is_super_admin


async def save_permission(db, actor, payload, permission=None):
    if permission and payload.name != permission.name and not is_super_admin(actor):
        raise HTTPException(403, "Only a super admin may rename permission keys")
    if permission is None:
        permission = Permission(**payload.model_dump())
        db.add(permission)
    else:
        for name, value in payload.model_dump().items():
            setattr(permission, name, value)
    await commit(db, "This permission name is already in use")
    return permission


async def delete_permission(db, permission):
    await db.delete(permission)
    await commit(db)

from fastapi import HTTPException

from app.admin.dependencies import CurrentAdmin
from app.permissions.catalog import permission_definition
from app.permissions.policies import can_admin


def require_permission(permission: str):
    permission_definition(permission)

    async def check(actor: CurrentAdmin):
        if not can_admin(actor, permission):
            raise HTTPException(403, "You do not have permission to perform this action")
        return actor

    # Refresh discovers the same key that this dependency enforces.
    check.required_permission = permission
    return check

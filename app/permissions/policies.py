from app.models import Role, User, UserStatus

STAFF_ROLES = {"super_admin", "moderator"}
SYSTEM_ROLES = STAFF_ROLES | {"student"}


def active_role_names(user: User) -> set[str]:
    return {role.name for role in user.roles if role.is_active}


def is_enabled(user: User) -> bool:
    return user.is_active and user.status == UserStatus.ACTIVE


def is_staff(user: User) -> bool:
    return is_enabled(user) and bool(active_role_names(user) - {"student"})


def is_student(user: User) -> bool:
    # Mixed-role or unverified accounts are excluded from the authenticated student API.
    return (
        is_enabled(user)
        and user.is_verified
        and active_role_names(user) == {"student"}
        and all(role.name == "student" for role in user.roles)
    )


def is_super_admin(user: User) -> bool:
    return is_staff(user) and "super_admin" in active_role_names(user)


def permission_names(user: User) -> set[str]:
    return {grant.name for role in user.roles if role.is_active for grant in role.permissions}


def has_permission(user: User, permission: str) -> bool:
    if not is_enabled(user):
        return False
    return is_super_admin(user) or permission in permission_names(user)


def can_admin(user: User, permission: str, target: User | Role | None = None) -> bool:
    """Shared policy for both route checks and template buttons."""
    if not is_staff(user):
        return False
    module, _, action = permission.partition(":")
    if target is not None and module == "users" and action == "delete" and target.id == user.id:
        return False
    if is_super_admin(user):
        return True
    if isinstance(target, Role):
        if action != "read" and target.name == "super_admin":
            return False
        if action == "delete" and target.name in SYSTEM_ROLES:
            return False
    if (
        isinstance(target, User)
        and action != "read"
        and any(role.name != "student" for role in target.roles)
    ):
        return False
    return has_permission(user, permission)

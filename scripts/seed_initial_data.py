import asyncio

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import AsyncSessionLocal, engine
from app.models import Permission, ReferralCode, Role, User, UserStatus
from app.permissions.catalog import (
    RESOURCE_MODULES,
    PermissionDefinition,
    discover_permissions,
    sync_permissions,
)
from app.repositories.users import user_query
from app.schemas.admin import AdminUserInput
from app.services.academic_catalog import seed_academic_catalog
from app.services.chatbot_kb import seed_chatbot_faqs

MODERATOR_PERMISSIONS = {
    "users:read",
    "roles:read",
    "permissions:read",
    "profiles:read",
    "profiles:update",
}


async def seed_initial_data(db: AsyncSession, app=None) -> User:
    """Create baseline data without overwriting existing role grants or accounts."""
    if app is None:
        from app.main import app

    catalog = discover_permissions(app)
    # Keep the original bootstrap keys, including profile permissions used by policies.
    for resource, display in RESOURCE_MODULES.items():
        for action in ("create", "read", "update", "delete"):
            name = f"{resource}:{action}"
            catalog[name] = PermissionDefinition(name, f"{action.title()} {resource}", display)
    await sync_permissions(db, catalog.values())
    permissions = {
        permission.name: permission for permission in (await db.scalars(select(Permission))).all()
    }

    roles = {role.name: role for role in (await db.scalars(select(Role))).all()}
    created_roles = set()
    for name, display in (
        ("super_admin", "Super Administrator"),
        ("moderator", "Moderator"),
        ("student", "Student"),
    ):
        if name not in roles:
            roles[name] = Role(
                name=name,
                display_name=display,
                description=f"Built-in {display.lower()} role",
                is_default=name == "student",
                is_active=True,
                permissions=[],
            )
            db.add(roles[name])
            created_roles.add(name)

    # Super admin always receives every discovered permission; moderator only gets defaults on first creation.
    super_current = {permission.name for permission in roles["super_admin"].permissions}
    roles["super_admin"].permissions.extend(
        permissions[grant] for grant in set(permissions) - super_current
    )
    if "moderator" in created_roles:
        mod_current = {permission.name for permission in roles["moderator"].permissions}
        roles["moderator"].permissions.extend(
            permissions[grant] for grant in MODERATOR_PERMISSIONS - mod_current
        )
    await db.flush()

    username, email = settings.SUPER_ADMIN_USERNAME.lower(), settings.SUPER_ADMIN_EMAIL.lower()
    existing = (
        await db.scalars(user_query().where(or_(User.username == username, User.email == email)))
    ).all()
    if existing:
        if (
            len(existing) != 1
            or existing[0].username != username
            or existing[0].email != email
            or not any(role.name == "super_admin" for role in existing[0].roles)
        ):
            raise ValueError(
                "Bootstrap username/email belongs to a different account; it will not be promoted"
            )
        admin = existing[0]
        admin.is_active = True
        admin.status = UserStatus.ACTIVE
        admin.is_verified = True
        admin.is_profile_approved = True
        admin.profile_approval_status = "approved"
    else:
        if settings.SUPER_ADMIN_PASSWORD is None:
            raise ValueError("Set SUPER_ADMIN_PASSWORD in .env before creating the initial account")
        payload = AdminUserInput(
            full_name="Super Administrator",
            username=username,
            email=email,
            password=settings.SUPER_ADMIN_PASSWORD.get_secret_value(),
            role_ids=[roles["super_admin"].id],
        )
        admin = User(
            full_name=payload.full_name,
            username=payload.username,
            email=str(payload.email),
            password=await hash_password(payload.password),
            is_active=True,
            status=UserStatus.ACTIVE,
            is_verified=True,
            is_profile_approved=True,
            profile_approval_status="approved",
            roles=[roles["super_admin"]],
        )
        db.add(admin)
        await db.flush()
    if not await db.scalar(select(ReferralCode).where(ReferralCode.code == "NOTO50")):
        db.add(
            ReferralCode(
                code="NOTO50",
                description="Default NotoLoop launch referral code",
                bonus_amount=50,
                is_active=True,
                created_by_user_id=admin.id,
            )
        )
    if not await db.scalar(select(ReferralCode).where(ReferralCode.code == "NOTOFREE")):
        db.add(
            ReferralCode(
                code="NOTOFREE",
                description="Official NotoLoop free-signup referral code",
                bonus_amount=0,
                is_active=True,
                created_by_user_id=admin.id,
            )
        )
    await seed_academic_catalog(db)
    await seed_chatbot_faqs(db)
    await db.commit()
    return admin


async def main():
    try:
        async with AsyncSessionLocal() as db:
            await seed_initial_data(db)
        print("Initial roles, permissions, and super admin are ready.")
        print(
            "Admin login: /admin | Credentials: SUPER_ADMIN_USERNAME and SUPER_ADMIN_PASSWORD in .env"
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

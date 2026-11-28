import secrets
from datetime import UTC, datetime

from fastapi import HTTPException

from app.admin.services.common import commit, list_page, selected_records
from app.core.security import hash_password
from app.models import Role, User, UserProfile, UserStatus
from app.permissions.policies import can_admin, is_super_admin
from app.repositories.users import user_query
from app.services.profile_photos import delete_profile_photo, store_profile_photo
from app.services.profiles import validated_profile_values


async def list_users(db, query="", page=1):
    return await list_page(
        db,
        User,
        [User.full_name, User.username, User.email],
        query,
        page,
        statement=user_query(),
    )


def authorize_target(actor, permission, target):
    if not can_admin(actor, permission, target):
        raise HTTPException(403, "You do not have permission to manage this account")


async def save_user(db, actor, payload, user=None):
    creating = user is None
    if creating:
        if not can_admin(actor, "users:create"):
            raise HTTPException(403, "You do not have permission to create users")
        if not payload.password:
            raise HTTPException(400, "A password is required for new users")
    else:
        authorize_target(actor, "users:update", user)

    roles = await selected_records(db, Role, payload.role_ids)
    if not is_super_admin(actor):
        if creating:
            allowed_roles = len(roles) == 1 and roles[0].name == "student"
        else:
            allowed_roles = {role.id for role in roles} == {role.id for role in user.roles}
        if not allowed_roles:
            raise HTTPException(403, "Only a super admin may assign staff roles or change roles")
    if any(not role.is_active for role in roles):
        raise HTTPException(400, "Choose active roles for this account")
    if not creating and user.id == actor.id and is_super_admin(actor):
        if (
            not payload.is_active
            or payload.status != UserStatus.ACTIVE
            or not any(role.name == "super_admin" for role in roles)
        ):
            raise HTTPException(400, "You cannot remove your own super admin access")

    values = payload.model_dump(exclude={"password", "role_ids"})
    if creating:
        user = User(
            **values,
            password=await hash_password(payload.password),
            roles=roles,
            is_verified=True,
            email_verified_at=datetime.now(UTC),
            referral_code=secrets.token_hex(6).upper(),
        )
        if any(role.name == "student" for role in roles):
            user.profile = UserProfile()
        db.add(user)
    else:
        for name, value in values.items():
            setattr(user, name, value)
        user.roles = roles
        if payload.password:
            user.password = await hash_password(payload.password)
    await commit(db, "Username or email is already registered")
    return user


async def delete_user(db, actor, user):
    authorize_target(actor, "users:delete", user)
    await db.delete(user)
    await commit(db)


async def save_profile(db, actor, user, payload, *, photo=None, storage=None):
    authorize_target(actor, "profiles:update", user)
    values = await validated_profile_values(db, payload, user.profile)
    if user.profile is None:
        if not can_admin(actor, "profiles:create", user):
            raise HTTPException(403, "You do not have permission to create this profile")
    old_photo = user.profile.profile_photo if user.profile else None
    user_id = user.id
    new_photo = await store_profile_photo(storage, photo, user_id) if photo is not None else None
    try:
        if user.profile is None:
            user.profile = UserProfile()
        for name, value in values.items():
            setattr(user.profile, name, value)
        if new_photo is not None:
            user.profile.profile_photo = new_photo
        await commit(db, "Profile choices changed. Reload the form and try again.")
    except BaseException:
        if new_photo:
            await delete_profile_photo(storage, new_photo, user_id)
        raise
    if new_photo and old_photo != new_photo:
        await delete_profile_photo(storage, old_photo, user_id)


async def approve_user_profile(db, actor, user):
    authorize_target(actor, "profiles:update", user)
    user.is_profile_approved = True
    user.profile_approval_status = "approved"
    user.profile_approved_at = datetime.now(UTC)
    user.profile_rejection_reason = None
    if user.profile is not None and user.profile.store_name:
        user.profile.has_store = True
        user.profile.is_store_verified = True
    await commit(db)

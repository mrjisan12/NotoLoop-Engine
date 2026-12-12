import secrets
from datetime import UTC, datetime

from fastapi import HTTPException

from app.admin.services.common import commit, list_page, selected_records
from app.core.security import hash_password
from app.models import Role, User, UserProfile, UserStatus
from app.permissions.policies import can_admin, is_super_admin
from app.repositories.users import user_query
from app.services.email import send_profile_approved_email, send_profile_rejected_email
from app.services.profile_photos import (
    delete_profile_photo,
    delete_store_banner,
    store_profile_photo,
    store_store_banner,
)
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


async def save_profile(db, actor, user, payload, *, photo=None, banner=None, storage=None):
    authorize_target(actor, "profiles:update", user)
    values = await validated_profile_values(db, payload, user.profile)
    if user.profile is None:
        if not can_admin(actor, "profiles:create", user):
            raise HTTPException(403, "You do not have permission to create this profile")
    old_photo = user.profile.profile_photo if user.profile else None
    old_banner = user.profile.store_banner if user.profile else None
    user_id = user.id
    new_photo = await store_profile_photo(storage, photo, user_id) if photo is not None else None
    new_banner = await store_store_banner(storage, banner, user_id) if banner is not None else None
    try:
        if user.profile is None:
            user.profile = UserProfile()
        for name, value in values.items():
            setattr(user.profile, name, value)
        if new_photo is not None:
            user.profile.profile_photo = new_photo
        if new_banner is not None:
            user.profile.store_banner = new_banner
        await commit(db, "Profile choices or store handle conflict. Check values and try again.")
    except BaseException:
        if new_photo:
            await delete_profile_photo(storage, new_photo, user_id)
        if new_banner:
            await delete_store_banner(storage, new_banner, user_id)
        raise
    if new_photo and old_photo != new_photo:
        await delete_profile_photo(storage, old_photo, user_id)
    if new_banner and old_banner != new_banner:
        await delete_store_banner(storage, old_banner, user_id)


async def approve_user_profile(db, actor, user, *, email_sender=None):
    authorize_target(actor, "profiles:update", user)
    now = datetime.now(UTC)
    should_send_email = user.approval_email_sent_at is None
    user.is_profile_approved = True
    user.profile_approval_status = "approved"
    if user.profile_approved_at is None:
        user.profile_approved_at = now
    user.profile_rejection_reason = None
    store_name = None
    if user.profile is not None and user.profile.store_name:
        user.profile.has_store = True
        user.profile.is_store_verified = True
        store_name = user.profile.store_name
    if should_send_email and email_sender is not None:
        user.approval_email_sent_at = now
    await commit(db)
    if should_send_email and email_sender is not None:
        try:
            await send_profile_approved_email(
                email_sender,
                to_email=user.email,
                full_name=user.full_name,
                store_name=store_name,
            )
            return True
        except HTTPException:
            return False
    return True


async def reject_user_profile(db, actor, user, reason: str | None = None, *, email_sender=None):
    authorize_target(actor, "profiles:update", user)
    cleaned_reason = reason.strip() if reason and reason.strip() else None
    user.is_profile_approved = False
    user.profile_approval_status = "rejected"
    user.profile_approved_at = None
    user.profile_rejection_reason = cleaned_reason
    if user.profile is not None:
        user.profile.is_store_verified = False
    await commit(db)
    if email_sender is not None:
        try:
            await send_profile_rejected_email(
                email_sender,
                to_email=user.email,
                full_name=user.full_name,
                reason=cleaned_reason,
            )
            return True
        except HTTPException:
            return False
    return True

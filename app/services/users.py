from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserProfile
from app.repositories.users import get_user
from app.schemas.auth import ProfileInput
from app.schemas.users import (
    PayoutUpdateInput,
    ProfileMediaRead,
    StoreSetupInput,
    StudentProfileDetailRead,
    StudentProfileUpdateInput,
    UsernameCheckRead,
)
from app.services.auth import public_profile, public_user
from app.services.profile_completion import compute_profile_completion
from app.services.profile_photos import (
    delete_profile_photo,
    delete_store_banner,
    store_profile_photo,
    store_store_banner,
)
from app.services.profiles import validated_profile_values
from app.services.storage import FileStorage

RESERVED_USERNAMES = {
    "admin",
    "api",
    "auth",
    "users",
    "user",
    "stores",
    "store",
    "resources",
    "account",
    "login",
    "signup",
    "forgot-password",
    "support",
    "notoloop",
    "system",
}

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{3,30}$")


def _ensure_profile(user: User) -> UserProfile:
    if user.profile is None:
        user.profile = UserProfile()
    return user.profile


def _sync_approval_status(user: User) -> None:
    completion = compute_profile_completion(user)
    if completion.is_complete:
        if not user.is_profile_approved and user.profile_approval_status in {
            "incomplete",
            "rejected",
        }:
            user.profile_approval_status = "pending_review"
            user.profile_submitted_at = datetime.now(UTC)
            user.profile_rejection_reason = None
    elif not user.is_profile_approved and user.profile_approval_status == "pending_review":
        user.profile_approval_status = "incomplete"


def _apply_payout_fields(profile: UserProfile, payout: PayoutUpdateInput | StoreSetupInput) -> None:
    profile.payout_method = payout.payout_method
    if payout.payout_method in {"bKash", "Nagad"}:
        profile.payout_wallet = payout.payout_wallet
        profile.bank_account_name = None
        profile.bank_account_number = None
        profile.bank_name = None
        profile.bank_district = None
        profile.bank_branch = None
        profile.bank_phone = None
    else:
        profile.payout_wallet = None
        profile.bank_account_name = payout.bank_account_name
        profile.bank_account_number = payout.bank_account_number
        profile.bank_name = payout.bank_name
        profile.bank_district = payout.bank_district
        profile.bank_branch = payout.bank_branch
        profile.bank_phone = payout.bank_phone


def build_profile_detail(user: User, storage: FileStorage | None = None) -> StudentProfileDetailRead:
    user_data = public_user(user, storage)
    return StudentProfileDetailRead(
        user=user_data,
        profile=user_data.profile,
        profile_completion=compute_profile_completion(user),
    )


async def check_username_availability(
    db: AsyncSession, raw_username: str, *, exclude_user_id: int | None = None
) -> UsernameCheckRead:
    cleaned = raw_username.strip()
    lowered = cleaned.lower()
    if not USERNAME_PATTERN.fullmatch(cleaned):
        return UsernameCheckRead(
            username=lowered,
            available=False,
            reason="Username must be 3–30 characters using letters, numbers, '_' or '-'.",
        )
    if lowered in RESERVED_USERNAMES:
        return UsernameCheckRead(
            username=lowered,
            available=False,
            reason="This username is reserved.",
        )

    user_conflict = await db.scalar(
        select(User.id).where(
            func.lower(User.username) == lowered,
            User.id != exclude_user_id if exclude_user_id is not None else True,
        )
    )
    if user_conflict is not None:
        return UsernameCheckRead(
            username=lowered,
            available=False,
            reason="This username is already taken.",
        )

    store_conflict = await db.scalar(
        select(UserProfile.id).where(
            func.lower(UserProfile.store_slug) == lowered,
            UserProfile.user_id != exclude_user_id if exclude_user_id is not None else True,
        )
    )
    if store_conflict is not None:
        return UsernameCheckRead(
            username=lowered,
            available=False,
            reason="This store handle is already taken.",
        )

    return UsernameCheckRead(username=lowered, available=True, reason=None)


async def update_student_profile(
    db: AsyncSession,
    user: User,
    payload: StudentProfileUpdateInput,
    storage: FileStorage | None = None,
) -> StudentProfileDetailRead:
    updates = payload.model_dump(exclude_unset=True)
    if "full_name" in updates:
        if updates["full_name"] is None:
            raise HTTPException(422, "full_name cannot be empty")
        user.full_name = updates.pop("full_name")
    if "phone_no" in updates:
        user.phone_no = updates.pop("phone_no")

    profile = _ensure_profile(user)
    profile_keys = set(ProfileInput.model_fields)
    lookup_data = {key: updates.pop(key) for key in list(updates) if key in profile_keys}
    if lookup_data:
        validated = await validated_profile_values(
            db, ProfileInput.model_validate(lookup_data), profile
        )
        for key, value in validated.items():
            setattr(profile, key, value)

    for key, value in updates.items():
        setattr(profile, key, value)

    await db.flush()
    refreshed = await get_user(db, user.id)
    _sync_approval_status(refreshed)
    await db.commit()
    return build_profile_detail(await get_user(db, user.id), storage)


async def upload_profile_image(
    db: AsyncSession,
    user: User,
    upload: UploadFile,
    storage: FileStorage,
    *,
    kind: Literal["avatar", "store_banner"],
) -> ProfileMediaRead:
    profile = _ensure_profile(user)
    store_fn = store_profile_photo if kind == "avatar" else store_store_banner
    delete_fn = delete_profile_photo if kind == "avatar" else delete_store_banner
    attr = "profile_photo" if kind == "avatar" else "store_banner"

    old_key = getattr(profile, attr)
    new_key = await store_fn(storage, upload, user.id)
    setattr(profile, attr, new_key)
    try:
        await db.flush()
        refreshed = await get_user(db, user.id)
        _sync_approval_status(refreshed)
        await db.commit()
    except BaseException:
        await db.rollback()
        await delete_fn(storage, new_key, user.id)
        raise

    if old_key and old_key != new_key:
        await delete_fn(storage, old_key, user.id)

    final_user = await get_user(db, user.id)
    return ProfileMediaRead(
        key=new_key,
        url=storage.url(new_key),
        profile=public_profile(final_user, storage),
        profile_completion=compute_profile_completion(final_user),
    )


async def update_student_payout(
    db: AsyncSession,
    user: User,
    payload: PayoutUpdateInput,
    storage: FileStorage | None = None,
) -> StudentProfileDetailRead:
    profile = _ensure_profile(user)
    _apply_payout_fields(profile, payload)
    await db.flush()
    refreshed = await get_user(db, user.id)
    _sync_approval_status(refreshed)
    await db.commit()
    return build_profile_detail(await get_user(db, user.id), storage)


async def setup_student_store(
    db: AsyncSession,
    user: User,
    payload: StoreSetupInput,
    storage: FileStorage | None = None,
) -> StudentProfileDetailRead:
    profile = _ensure_profile(user)
    desired_handle = payload.username or profile.store_slug or user.username
    check = await check_username_availability(db, desired_handle, exclude_user_id=user.id)
    if not check.available:
        raise HTTPException(409, check.reason or "This store username is unavailable")

    profile.has_store = True
    profile.store_name = payload.store_name
    profile.store_slug = desired_handle
    if payload.username is not None and len(payload.username) >= 3 and "-" not in payload.username:
        user.username = payload.username
    if payload.store_tagline is not None:
        profile.store_tagline = payload.store_tagline
    if payload.bio is not None:
        profile.store_bio = payload.bio
    if payload.focus_courses is not None:
        profile.focus_courses = payload.focus_courses
    if payload.payout_method is not None:
        _apply_payout_fields(profile, payload)

    try:
        await db.flush()
        refreshed = await get_user(db, user.id)
        _sync_approval_status(refreshed)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "This store username is already taken") from None

    return build_profile_detail(await get_user(db, user.id), storage)


async def submit_profile_for_approval(
    db: AsyncSession,
    user: User,
    storage: FileStorage | None = None,
) -> StudentProfileDetailRead:
    completion = compute_profile_completion(user)
    if not completion.is_complete:
        raise HTTPException(
            422,
            f"Profile is {completion.percentage}% complete. Complete 100% of all sections before submitting for approval.",
        )
    if not user.is_profile_approved:
        user.profile_approval_status = "pending_review"
        user.profile_submitted_at = datetime.now(UTC)
        user.profile_rejection_reason = None
        await db.commit()
    return build_profile_detail(await get_user(db, user.id), storage)

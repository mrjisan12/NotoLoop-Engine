import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import (
    DUMMY_HASH,
    create_access_token,
    generate_otp_code,
    generate_refresh_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models import (
    EmailVerification,
    ReferralCode,
    RefreshToken,
    Role,
    User,
    UserProfile,
    UserStatus,
    VerificationPurpose,
)
from app.permissions.policies import is_enabled, is_student
from app.repositories.users import get_user, user_query
from app.schemas.auth import (
    ChangePasswordInput,
    ProfileRead,
    ResetPasswordInput,
    SignupInput,
    UserRead,
    VerifyOtpInput,
)
from app.services.email import (
    EmailSender,
    dispatch_email,
    send_password_reset_otp_email,
    send_registration_success_email,
    send_signup_otp_email,
)
from app.services.profile_completion import compute_profile_completion
from app.services.profiles import validated_profile_values
from app.services.storage import FileStorage


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


async def authenticate_credentials(db: AsyncSession, identifier: str, password: str) -> User | None:
    identifier = identifier.strip().lower()
    user = await db.scalar(
        user_query().where(or_(User.email == identifier, User.username == identifier))
    )
    valid = await verify_password(password, user.password if user else DUMMY_HASH)
    return user if user and valid else None


async def _generate_unique_username(
    db: AsyncSession, email: str, preferred: str | None = None
) -> str:
    if preferred:
        return preferred.lower()
    local = re.sub(r"[^a-z0-9_]", "_", email.split("@", 1)[0].lower()).strip("_") or "student"
    base = local[:22]
    if len(base) < 3:
        base = f"{base}_user"
    candidate = base
    while await db.scalar(select(User.id).where(User.username == candidate)) is not None:
        candidate = f"{base[:20]}_{secrets.token_hex(2)}"
    return candidate


async def validate_signup_referral_code(db: AsyncSession, code: str) -> ReferralCode:
    normalized = code.strip().upper()
    referral = await db.scalar(
        select(ReferralCode).where(func.upper(ReferralCode.code) == normalized)
    )
    now = datetime.now(UTC)
    if referral is None or not referral.is_active:
        raise HTTPException(400, "Invalid or inactive referral code")
    if referral.expires_at is not None and _as_utc(referral.expires_at) <= now:
        raise HTTPException(400, "This referral code has expired")
    if referral.max_uses is not None and referral.used_count >= referral.max_uses:
        raise HTTPException(400, "This referral code has reached its usage limit")
    return referral


async def _create_otp_record(
    db: AsyncSession, user: User, purpose: VerificationPurpose
) -> str:
    await db.execute(
        delete(EmailVerification).where(
            EmailVerification.user_id == user.id,
            EmailVerification.purpose == purpose,
        )
    )
    otp = generate_otp_code()
    db.add(
        EmailVerification(
            user_id=user.id,
            email=user.email,
            otp=otp,
            purpose=purpose,
            attempts=0,
            expires_at=datetime.now(UTC) + timedelta(minutes=settings.OTP_EXPIRE_MINUTES),
        )
    )
    await db.flush()
    return otp


async def _issue_token_pair(db: AsyncSession, user: User) -> tuple[str, str]:
    access_token = create_access_token(user.id, user.password)
    raw_refresh = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(raw_refresh),
            expires_at=datetime.now(UTC) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    await db.commit()
    return access_token, raw_refresh


FREE_SIGNUP_REFERRAL_CODE = "NOTOFREE"
SIGNUP_FEE_BDT = 100


async def signup_student(
    db: AsyncSession,
    payload: SignupInput,
    email_sender: EmailSender,
    *,
    background_tasks: BackgroundTasks | None = None,
) -> tuple[User, ReferralCode | None]:
    role = await db.scalar(select(Role).where(Role.name == "student", Role.is_active.is_(True)))
    if role is None:
        raise HTTPException(503, "Student registration is unavailable. Run the initial seeder.")

    normalized_code = (payload.referral_code or "").strip().upper()
    if settings.SIGNUP_FEE_ENABLED:
        if normalized_code == FREE_SIGNUP_REFERRAL_CODE:
            referral: ReferralCode | None = await validate_signup_referral_code(
                db, FREE_SIGNUP_REFERRAL_CODE
            )
            signup_fee_amount = 0
            registration_payment_status = "free"
        else:
            referral = None
            signup_fee_amount = SIGNUP_FEE_BDT
            registration_payment_status = "payment_required"
    else:
        referral = (
            await validate_signup_referral_code(db, normalized_code)
            if normalized_code
            else None
        )
        signup_fee_amount = 0
        registration_payment_status = "free"

    profile_values = await validated_profile_values(db, payload.profile) if payload.profile else {}

    existing_by_email = await db.scalar(user_query().where(User.email == payload.email))
    if existing_by_email is not None:
        if existing_by_email.is_verified:
            raise HTTPException(409, "Email is already registered")
        if payload.username and payload.username != existing_by_email.username:
            username_taken = await db.scalar(
                select(User.id).where(
                    User.username == payload.username, User.id != existing_by_email.id
                )
            )
            if username_taken is not None:
                raise HTTPException(409, "Username is already registered")
            existing_by_email.username = payload.username

        existing_by_email.full_name = payload.full_name
        existing_by_email.phone_no = payload.phone_no
        existing_by_email.password = await hash_password(payload.password)
        existing_by_email.signup_referral_code_id = referral.id if referral else None
        existing_by_email.signup_fee_amount = signup_fee_amount
        existing_by_email.registration_payment_status = registration_payment_status
        existing_by_email.status = UserStatus.PENDING
        if existing_by_email.profile is None:
            existing_by_email.profile = UserProfile(**profile_values)
        else:
            for key, value in profile_values.items():
                setattr(existing_by_email.profile, key, value)
        user = existing_by_email
    else:
        if payload.username:
            username_taken = await db.scalar(
                select(User.id).where(User.username == payload.username)
            )
            if username_taken is not None:
                raise HTTPException(409, "Username is already registered")
        username = await _generate_unique_username(db, str(payload.email), payload.username)
        user = User(
            full_name=payload.full_name,
            username=username,
            email=str(payload.email),
            phone_no=payload.phone_no,
            password=await hash_password(payload.password),
            status=UserStatus.PENDING,
            is_active=True,
            is_verified=False,
            is_profile_approved=False,
            profile_approval_status="incomplete",
            referral_code=secrets.token_hex(6).upper(),
            signup_referral_code_id=referral.id if referral else None,
            signup_fee_amount=signup_fee_amount,
            registration_payment_status=registration_payment_status,
            roles=[role],
            profile=UserProfile(**profile_values),
        )
        db.add(user)

    try:
        await db.flush()
        otp = await _create_otp_record(db, user, VerificationPurpose.SIGNUP)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Username or email is already registered") from None
    except Exception:
        await db.rollback()
        raise

    await dispatch_email(
        background_tasks,
        send_signup_otp_email,
        email_sender,
        to_email=user.email,
        full_name=user.full_name,
        otp=otp,
    )
    return await get_user(db, user.id), referral


async def _verify_otp_record(
    db: AsyncSession, email: str, otp: str, purpose: VerificationPurpose
) -> tuple[User, EmailVerification]:
    user = await db.scalar(user_query().where(User.email == email))
    if user is None:
        raise HTTPException(400, "Invalid or expired verification code")

    record = await db.scalar(
        select(EmailVerification)
        .where(
            EmailVerification.user_id == user.id,
            EmailVerification.purpose == purpose,
        )
        .order_by(EmailVerification.id.desc())
    )
    now = datetime.now(UTC)
    if record is None or _as_utc(record.expires_at) <= now:
        raise HTTPException(400, "Verification code has expired. Please request a new code.")
    if record.attempts >= settings.OTP_MAX_ATTEMPTS:
        raise HTTPException(429, "Too many invalid OTP attempts. Please request a new code.")

    if not hmac.compare_digest(record.otp, otp):
        record.attempts += 1
        await db.commit()
        raise HTTPException(400, "Invalid verification code")

    return user, record


async def verify_signup_otp(
    db: AsyncSession,
    payload: VerifyOtpInput,
    email_sender: EmailSender,
    *,
    background_tasks: BackgroundTasks | None = None,
) -> tuple[User, str | None, str | None]:
    user, _ = await _verify_otp_record(db, str(payload.email), payload.otp, VerificationPurpose.SIGNUP)
    if user.is_verified:
        raise HTTPException(400, "Email is already verified")

    now = datetime.now(UTC)
    user.is_verified = True
    user.email_verified_at = now

    if user.signup_referral_code_id is not None:
        referral = await db.get(ReferralCode, user.signup_referral_code_id)
        if referral is not None and referral.is_active:
            referral.used_count += 1
            if referral.bonus_amount > 0 and user.profile is not None:
                user.profile.wallet_balance += referral.bonus_amount

    await db.execute(
        delete(EmailVerification).where(
            EmailVerification.user_id == user.id,
            EmailVerification.purpose == VerificationPurpose.SIGNUP,
        )
    )

    if settings.SIGNUP_FEE_ENABLED and user.registration_payment_status not in {"free", "paid"}:
        user.status = UserStatus.PENDING
        await db.commit()
        return await get_user(db, user.id), None, None

    if user.registration_payment_status not in {"free", "paid"}:
        user.registration_payment_status = "free"
        user.signup_fee_amount = 0

    user.status = UserStatus.ACTIVE
    user.last_login_at = now
    access_token, raw_refresh = await _issue_token_pair(db, user)

    try:
        await dispatch_email(
            background_tasks,
            send_registration_success_email,
            email_sender,
            to_email=user.email,
            full_name=user.full_name,
        )
    except HTTPException:
        # Verification already committed; don't block login if welcome email fails transiently.
        pass

    return await get_user(db, user.id), access_token, raw_refresh


def _can_reset_password(user: User) -> bool:
    if not user.is_verified:
        return False
    if is_enabled(user):
        return True
    return (
        not settings.SIGNUP_FEE_ENABLED
        and user.is_active
        and user.status == UserStatus.PENDING
        and user.registration_payment_status == "payment_required"
    )


async def resend_otp_code(
    db: AsyncSession, email: str, purpose: VerificationPurpose, email_sender: EmailSender
) -> None:
    normalized_email = email.strip().lower()
    user = await db.scalar(user_query().where(func.lower(User.email) == normalized_email))
    if user is None:
        if purpose == VerificationPurpose.RESET_PASSWORD:
            return
        raise HTTPException(404, "No pending account found for this email")

    if purpose == VerificationPurpose.SIGNUP and user.is_verified:
        raise HTTPException(400, "This email is already verified. Please sign in.")

    if purpose == VerificationPurpose.RESET_PASSWORD and not _can_reset_password(user):
        return

    latest = await db.scalar(
        select(EmailVerification)
        .where(EmailVerification.user_id == user.id, EmailVerification.purpose == purpose)
        .order_by(EmailVerification.id.desc())
    )
    if latest is not None:
        elapsed = (datetime.now(UTC) - _as_utc(latest.created_at)).total_seconds()
        remaining = int(settings.OTP_RESEND_COOLDOWN_SECONDS - elapsed)
        if remaining > 0:
            raise HTTPException(
                429,
                f"Please wait {remaining} seconds before requesting another code.",
                headers={"Retry-After": str(remaining)},
            )

    otp = await _create_otp_record(db, user, purpose)
    if purpose == VerificationPurpose.SIGNUP:
        await send_signup_otp_email(
            email_sender, to_email=user.email, full_name=user.full_name, otp=otp
        )
    else:
        await send_password_reset_otp_email(
            email_sender, to_email=user.email, full_name=user.full_name, otp=otp
        )
    await db.commit()


async def login_student(db: AsyncSession, identifier: str, password: str) -> tuple[User, str, str]:
    user = await authenticate_credentials(db, identifier, password)
    if user is None:
        raise HTTPException(
            401,
            "Invalid credentials or account unavailable",
            headers={"WWW-Authenticate": "Bearer"},
        )
    has_only_student = all(role.name == "student" for role in user.roles) and any(
        role.is_active and role.name == "student" for role in user.roles
    )
    if not has_only_student:
        raise HTTPException(
            401,
            "Invalid credentials or account unavailable",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_verified:
        raise HTTPException(
            403,
            "Email not verified. Please verify your account with the 6-digit OTP.",
        )
    if user.registration_payment_status not in {"free", "paid"}:
        if settings.SIGNUP_FEE_ENABLED:
            raise HTTPException(
                402,
                f"Registration payment of BDT {user.signup_fee_amount or SIGNUP_FEE_BDT} is required before you can sign in.",
            )
        user.registration_payment_status = "free"
        user.signup_fee_amount = 0
        if user.status == UserStatus.PENDING:
            user.status = UserStatus.ACTIVE
    if not is_enabled(user):
        raise HTTPException(403, "Your account is inactive or suspended. Contact support.")

    user.last_login_at = datetime.now(UTC)
    access_token, raw_refresh = await _issue_token_pair(db, user)
    return await get_user(db, user.id), access_token, raw_refresh


async def refresh_student_tokens(db: AsyncSession, raw_refresh: str) -> tuple[User, str, str]:
    token_row = await db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_refresh))
    )
    now = datetime.now(UTC)
    if (
        token_row is None
        or token_row.revoked_at is not None
        or _as_utc(token_row.expires_at) <= now
    ):
        raise HTTPException(
            401,
            "Invalid or expired refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await get_user(db, token_row.user_id)
    if user is None or not is_student(user):
        token_row.revoked_at = now
        await db.commit()
        raise HTTPException(
            401,
            "Invalid or expired refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_row.revoked_at = now
    access_token, new_refresh = await _issue_token_pair(db, user)
    return user, access_token, new_refresh


async def logout_student(db: AsyncSession, raw_refresh: str | None) -> None:
    if not raw_refresh:
        return
    token_row = await db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_refresh))
    )
    if token_row is not None and token_row.revoked_at is None:
        token_row.revoked_at = datetime.now(UTC)
        await db.commit()


async def request_password_reset(
    db: AsyncSession, email: str, email_sender: EmailSender
) -> None:
    await resend_otp_code(db, email, VerificationPurpose.RESET_PASSWORD, email_sender)


async def reset_student_password(db: AsyncSession, payload: ResetPasswordInput) -> None:
    user, _ = await _verify_otp_record(
        db, str(payload.email), payload.otp, VerificationPurpose.RESET_PASSWORD
    )
    if not _can_reset_password(user):
        raise HTTPException(400, "Account is not eligible for password reset")

    now = datetime.now(UTC)
    user.password = await hash_password(payload.new_password)
    if not settings.SIGNUP_FEE_ENABLED and user.status == UserStatus.PENDING and user.registration_payment_status == "payment_required":
        user.registration_payment_status = "free"
        user.signup_fee_amount = 0
        user.status = UserStatus.ACTIVE

    # Invalidate reset OTPs and revoke all active refresh tokens.
    await db.execute(
        delete(EmailVerification).where(
            EmailVerification.user_id == user.id,
            EmailVerification.purpose == VerificationPurpose.RESET_PASSWORD,
        )
    )
    active_tokens = (
        await db.scalars(
            select(RefreshToken).where(
                RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
            )
        )
    ).all()
    for row in active_tokens:
        row.revoked_at = now

    await db.commit()


async def change_student_password(
    db: AsyncSession, user: User, payload: ChangePasswordInput
) -> tuple[User, str, str]:
    if not await verify_password(payload.current_password, user.password):
        raise HTTPException(400, "Current password is incorrect.")

    now = datetime.now(UTC)
    user.password = await hash_password(payload.new_password)

    active_tokens = (
        await db.scalars(
            select(RefreshToken).where(
                RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
            )
        )
    ).all()
    for row in active_tokens:
        row.revoked_at = now

    access_token, raw_refresh = await _issue_token_pair(db, user)
    return await get_user(db, user.id), access_token, raw_refresh


def public_profile(user: User, storage: FileStorage | None = None) -> ProfileRead | None:
    if user.profile is None:
        return None
    profile_data = ProfileRead.model_validate(user.profile)
    if storage is not None:
        profile_data.avatar_url = storage.url(user.profile.profile_photo)
        profile_data.store_banner_url = storage.url(user.profile.store_banner)
    return profile_data


def public_user(user: User, storage: FileStorage | None = None) -> UserRead:
    # Explicit output schema keeps password hashes and internal verification data private.
    return UserRead(
        id=user.id,
        full_name=user.full_name,
        username=user.username,
        email=user.email,
        phone_no=user.phone_no,
        status=user.status,
        is_active=user.is_active,
        is_verified=user.is_verified,
        is_profile_approved=user.is_profile_approved,
        profile_approval_status=user.profile_approval_status,
        profile_rejection_reason=user.profile_rejection_reason,
        referral_code=user.referral_code,
        referred_by_user_id=user.referred_by_user_id,
        signup_referral_code_id=user.signup_referral_code_id,
        signup_fee_amount=user.signup_fee_amount,
        registration_payment_status=user.registration_payment_status,
        registration_payment_reference=user.registration_payment_reference,
        approval_email_sent_at=user.approval_email_sent_at,
        email_verified_at=user.email_verified_at,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
        roles=sorted(role.name for role in user.roles if role.is_active),
        profile=public_profile(user, storage),
        profile_completion=compute_profile_completion(user) if user.profile else None,
    )

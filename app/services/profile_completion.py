from __future__ import annotations

from app.models import User
from app.schemas.auth import ProfileChecklistItemRead, ProfileCompletionRead


def compute_profile_completion(user: User) -> ProfileCompletionRead:
    """Compute profile completion progress matching notoloop-aurora's 6-item tracker."""
    profile = user.profile
    inst = profile.institution if profile else None
    inst_label = inst.name if inst else "Institution"
    dept_label = (profile.department if profile else None) or "Department"

    has_academic = bool(
        user.full_name
        and user.full_name.strip()
        and profile is not None
        and profile.study_level_id is not None
        and profile.institution_id is not None
        and (profile.department or profile.subject_id is not None)
        and profile.academic_year
        and profile.academic_year.strip()
    )
    has_contact = bool(user.email and "@" in user.email and user.phone_no and user.phone_no.strip())
    has_avatar = bool(profile is not None and profile.profile_photo and profile.profile_photo.strip())
    has_store = bool(
        profile is not None
        and profile.store_name
        and profile.store_name.strip()
        and profile.store_slug
        and profile.store_slug.strip()
        and profile.store_bio
        and profile.store_bio.strip()
    )
    has_payout = bool(
        profile is not None
        and (
            (
                profile.payout_method == "Bank Account"
                and profile.bank_account_name
                and profile.bank_account_number
                and profile.bank_name
                and profile.bank_branch
            )
            or (
                profile.payout_method in {"bKash", "Nagad"}
                and profile.payout_wallet
                and profile.payout_wallet.strip()
            )
        )
    )
    has_student_id = bool(
        profile is not None and profile.student_id_number and profile.student_id_number.strip()
    )

    payout_desc = "Set up bKash, Nagad or Bank Account to receive payouts"
    if has_payout and profile is not None:
        if profile.payout_method == "Bank Account":
            payout_desc = f"{profile.bank_name} ({profile.bank_account_number})"
        else:
            payout_desc = f"{profile.payout_method}: {profile.payout_wallet}"

    items = [
        ProfileChecklistItemRead(
            id="academic",
            title="Academic Details",
            description=f"{inst_label} • {dept_label}",
            weight=20,
            completed=has_academic,
            badge_text="+20%",
        ),
        ProfileChecklistItemRead(
            id="contact",
            title="Verified Student Contact",
            description=f"{user.email} • {user.phone_no}" if has_contact else "Add phone number",
            weight=20,
            completed=has_contact,
            badge_text="+20%",
        ),
        ProfileChecklistItemRead(
            id="avatar",
            title="Profile Photo / Avatar",
            description="Profile photo uploaded" if has_avatar else "Upload recognizable photo",
            weight=15,
            completed=has_avatar,
            badge_text="+15%",
        ),
        ProfileChecklistItemRead(
            id="store",
            title="Study Hub & Store Identity",
            description=profile.store_name if has_store and profile else "Set store name & bio",
            weight=20,
            completed=has_store,
            badge_text="+20%",
        ),
        ProfileChecklistItemRead(
            id="payout",
            title="Receiving Payment Account",
            description=payout_desc,
            weight=15,
            completed=has_payout,
            badge_text="+15%",
        ),
        ProfileChecklistItemRead(
            id="student_id",
            title="Student ID Verification",
            description=f"ID: {profile.student_id_number}" if has_student_id and profile else "Add student ID",
            weight=10,
            completed=has_student_id,
            badge_text="+10%",
        ),
    ]

    completed_count = sum(1 for item in items if item.completed)
    percentage = min(sum(item.weight for item in items if item.completed), 100)
    is_complete = percentage >= 100
    is_store_public = bool(
        is_complete and user.is_profile_approved and user.is_active and user.is_verified
    )

    return ProfileCompletionRead(
        percentage=percentage,
        is_complete=is_complete,
        is_profile_approved=user.is_profile_approved,
        is_store_public=is_store_public,
        status="active" if is_store_public else "pending",
        approval_status=user.profile_approval_status,
        completed_count=completed_count,
        total_count=len(items),
        items=items,
    )

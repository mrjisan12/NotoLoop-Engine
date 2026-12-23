from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import UTC, datetime

import jwt
from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import response_cache
from app.core.config import settings
from app.core.security import (
    create_admin_access_token,
    create_resource_download_token,
    decode_resource_download_token,
)
from app.models import (
    DocumentType,
    Institution,
    ResourcePurchase,
    ResourceStatus,
    StoreResource,
    Subject,
    User,
)
from app.permissions.policies import is_staff
from app.schemas.my_resources import (
    AdminLoginInput,
    AdminLoginRead,
    AdminStaffSummaryRead,
    ModerationDecisionInput,
    ModerationDecisionRead,
    ModerationQueueItemRead,
    ModerationQueueListData,
    ModerationQueueSellerRead,
    MyResourceCreateInput,
    MyResourceDeleteRead,
    MyResourceDownloadRead,
    MyResourceListData,
    MyResourceRead,
    MyResourceSummaryRead,
    MyResourceUpdateInput,
)
from app.services.auth import authenticate_credentials
from app.services.previews import encode_preview_pages, generate_resource_previews
from app.services.profile_completion import compute_profile_completion, require_complete_profile
from app.services.resources import (
    _display_level_label,
    _effective_study_level,
    _load_study_level_token_map,
    _parse_string_list,
)
from app.services.storage import (
    FileStorage,
    delete_resource_pdf,
    sanitize_pdf_filename,
    store_resource_pdf,
)
from app.services.stores import _media_url

SIGNED_DOWNLOAD_TTL_SECONDS = 300

STATUS_LABEL_MAP = {
    ResourceStatus.DRAFT.value: "Draft",
    ResourceStatus.IN_REVIEW.value: "In Review",
    ResourceStatus.PUBLISHED.value: "Published",
    ResourceStatus.UNLISTED.value: "Unlisted",
    ResourceStatus.REJECTED.value: "Rejected",
}


def compute_moderation_progress(seller: User, status: str) -> tuple[int, str]:
    is_account_verified = bool(
        seller.is_verified
        and (seller.is_profile_approved or compute_profile_completion(seller).is_complete)
    )
    if not is_account_verified:
        return 0, "Account Unverified"
    if status == ResourceStatus.PUBLISHED.value:
        return 100, "Published"
    if status == ResourceStatus.UNLISTED.value:
        return 75, "Approved (Paused)"
    if status == ResourceStatus.IN_REVIEW.value:
        return 50, "Content In Review"
    if status == ResourceStatus.REJECTED.value:
        return 25, "Rejected — Needs Revision"
    return 25, "Draft (Not Submitted)"


def _encode_whats_included(value: list[str] | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        items = _parse_string_list(value)
    else:
        items = [str(item).strip() for item in value if str(item).strip()]
    return json.dumps(items) if items else None


def _serialize_my_resource(
    resource: StoreResource, storage: FileStorage | None = None
) -> MyResourceRead:
    seller = resource.seller
    profile = seller.profile
    inst = resource.institution or (profile.institution if profile else None)
    uni_code = (inst.short_name or inst.name) if inst else None
    level = _effective_study_level(resource)
    subj_label = (
        resource.subject.name
        if resource.subject is not None
        else resource.department or resource.course_code
    )
    score, stage = compute_moderation_progress(seller, resource.status)

    return MyResourceRead(
        id=resource.id,
        slug=resource.slug,
        title=resource.title,
        description=resource.description,
        course_code=resource.course_code,
        course_name=resource.course_name,
        department=resource.department,
        university=uni_code,
        level=_display_level_label(level),
        subject=subj_label,
        doc_type=resource.doc_type,
        price=resource.price,
        original_price=resource.original_price,
        page_count=resource.page_count,
        format=resource.format or "PDF",
        language=resource.language or "English",
        semester=resource.semester,
        whats_included=_parse_string_list(resource.whats_included),
        status=resource.status,
        status_label=STATUS_LABEL_MAP.get(resource.status, resource.status.title()),
        moderation_score=score,
        moderation_stage=stage,
        rejection_reason=resource.rejection_reason,
        sales_count=resource.sales_count,
        earnings=resource.price * resource.sales_count,
        downloads_count=resource.downloads_count,
        rating=round(float(resource.rating_avg or 0.0), 1),
        review_count=resource.reviews_count,
        file_original_name=resource.file_original_name,
        file_size_bytes=resource.file_size_bytes,
        thumbnail_url=_media_url(resource.thumbnail_key, storage),
        submitted_at=resource.submitted_at,
        moderated_at=resource.moderated_at,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


async def _generate_unique_resource_slug(
    db: AsyncSession, title: str, *, exclude_id: int | None = None
) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.strip().lower()).strip("-") or "note"
    base = base[:140]
    suffix = 0
    while True:
        candidate = base if suffix == 0 else f"{base[:132]}-{suffix}"
        existing_id = await db.scalar(
            select(StoreResource.id).where(
                StoreResource.slug == candidate,
                StoreResource.id != exclude_id if exclude_id is not None else True,
            )
        )
        if existing_id is None:
            return candidate
        suffix += 1


async def _resolve_fixed_doc_type(db: AsyncSession, raw_value: str) -> str:
    cleaned = raw_value.strip().lower()
    active_types = list(
        (
            await db.scalars(
                select(DocumentType)
                .where(DocumentType.is_active.is_(True))
                .order_by(DocumentType.sort_order.asc(), DocumentType.name.asc())
            )
        ).all()
    )
    for dt in active_types:
        if cleaned in {dt.name.lower(), dt.slug.lower()}:
            return dt.name
    allowed = ", ".join(dt.name for dt in active_types) or "Notes"
    raise HTTPException(
        422, f"Invalid document type '{raw_value}'. Choose one of: {allowed}."
    )


async def _resolve_academic_refs(
    db: AsyncSession,
    creator: User,
    *,
    university: str | None = None,
    level: str | None = None,
    subject: str | None = None,
    use_profile_defaults: bool = False,
) -> tuple[int | None, int | None, int | None]:
    profile = creator.profile

    institution_id = profile.institution_id if (use_profile_defaults and profile) else None
    if university is not None:
        cleaned_uni = university.strip().lower()
        if not cleaned_uni:
            institution_id = None
        else:
            inst = await db.scalar(
                select(Institution).where(
                    Institution.is_active.is_(True),
                    or_(
                        func.lower(Institution.slug) == cleaned_uni,
                        func.lower(func.coalesce(Institution.short_name, "")) == cleaned_uni,
                        func.lower(Institution.name) == cleaned_uni,
                    ),
                )
            )
            if inst is None:
                raise HTTPException(422, f"Unknown or inactive institution '{university}'.")
            institution_id = inst.id

    study_level_id = profile.study_level_id if (use_profile_defaults and profile) else None
    if level is not None:
        cleaned_lvl = re.sub(r"[\s_-]+", "", level.strip().lower())
        if not cleaned_lvl:
            study_level_id = None
        else:
            token_map = await _load_study_level_token_map(db)
            matched_id = token_map.get(cleaned_lvl)
            if matched_id is None:
                raise HTTPException(422, f"Unknown or inactive study level '{level}'.")
            study_level_id = matched_id

    subject_id: int | None = None
    if subject is not None:
        cleaned_subj = subject.strip().lower()
        if not cleaned_subj:
            subject_id = None
        else:
            subj = await db.scalar(
                select(Subject).where(
                    Subject.is_active.is_(True),
                    func.lower(Subject.name) == cleaned_subj,
                )
            )
            if subj is None:
                raise HTTPException(422, f"Unknown or inactive subject '{subject}'.")
            subject_id = subj.id

    return institution_id, study_level_id, subject_id


async def _fetch_owned_resource(
    db: AsyncSession, resource_id: int, creator: User
) -> StoreResource:
    resource = await db.scalar(
        select(StoreResource).where(
            StoreResource.id == resource_id,
            StoreResource.deleted_at.is_(None),
        )
    )
    if resource is None:
        raise HTTPException(404, "Resource not found")
    if resource.seller_id != creator.id:
        raise HTTPException(403, "You do not have permission to manage this resource")
    return resource


async def list_my_resources(
    db: AsyncSession,
    creator: User,
    storage: FileStorage | None = None,
    *,
    status: str | None = None,
    search: str | None = None,
    page: int = 1,
    limit: int = 20,
) -> MyResourceListData:
    all_owned = list(
        (
            await db.scalars(
                select(StoreResource)
                .where(
                    StoreResource.seller_id == creator.id,
                    StoreResource.deleted_at.is_(None),
                )
                .order_by(StoreResource.created_at.desc(), StoreResource.id.desc())
            )
        ).all()
    )

    summary = MyResourceSummaryRead(
        total_uploads=len(all_owned),
        published_count=sum(1 for r in all_owned if r.status == ResourceStatus.PUBLISHED.value),
        in_review_count=sum(1 for r in all_owned if r.status == ResourceStatus.IN_REVIEW.value),
        draft_count=sum(1 for r in all_owned if r.status == ResourceStatus.DRAFT.value),
        unlisted_count=sum(1 for r in all_owned if r.status == ResourceStatus.UNLISTED.value),
        rejected_count=sum(1 for r in all_owned if r.status == ResourceStatus.REJECTED.value),
        total_sales=sum(r.sales_count for r in all_owned),
        total_earnings=sum(r.price * r.sales_count for r in all_owned),
    )

    filtered = all_owned
    if status and status.strip():
        key = status.strip().lower().replace(" ", "_")
        if key == "unpublished":
            filtered = [r for r in filtered if r.status != ResourceStatus.PUBLISHED.value]
        elif key != "all":
            if key not in STATUS_LABEL_MAP:
                raise HTTPException(
                    422,
                    "Invalid status filter. Use all, unpublished, draft, in_review, published, unlisted, or rejected.",
                )
            filtered = [r for r in filtered if r.status == key]

    if search and search.strip():
        q = search.strip().lower()
        filtered = [
            r
            for r in filtered
            if q in r.title.lower()
            or q in (r.course_code or "").lower()
            or q in (r.course_name or "").lower()
            or q in (r.doc_type or "").lower()
        ]

    total = len(filtered)
    total_pages = max(1, math.ceil(total / limit)) if total > 0 else 1
    offset = (page - 1) * limit
    page_rows = filtered[offset : offset + limit]

    return MyResourceListData(
        summary=summary,
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        items=[_serialize_my_resource(r, storage) for r in page_rows],
    )


async def create_my_resource(
    db: AsyncSession,
    creator: User,
    payload: MyResourceCreateInput,
    upload,
    storage: FileStorage,
) -> MyResourceRead:
    require_complete_profile(creator, "upload or publish study resources")
    resolved_doc_type = await _resolve_fixed_doc_type(db, payload.doc_type)
    institution_id, study_level_id, subject_id = await _resolve_academic_refs(
        db,
        creator,
        university=payload.university,
        level=payload.level,
        subject=payload.subject,
        use_profile_defaults=True,
    )
    slug = await _generate_unique_resource_slug(db, payload.title)

    pdf_key, orig_name, size_bytes, detected_pages = await store_resource_pdf(
        storage,
        upload,
        max_bytes=settings.RESOURCE_PDF_MAX_BYTES,
        owner_id=creator.id,
    )
    effective_pages = payload.page_count or detected_pages
    pdf_bytes = await storage.get(pdf_key)
    thumb_key, preview_keys = await generate_resource_previews(
        storage,
        owner_id=creator.id,
        title=payload.title,
        course_code=payload.course_code,
        doc_type=resolved_doc_type,
        page_count=effective_pages,
        pdf_bytes=pdf_bytes,
    )

    now = datetime.now(UTC)
    resource = StoreResource(
        seller_id=creator.id,
        institution_id=institution_id,
        study_level_id=study_level_id,
        subject_id=subject_id,
        slug=slug,
        title=payload.title,
        course_code=payload.course_code,
        course_name=payload.course_name,
        department=payload.department,
        doc_type=resolved_doc_type,
        description=payload.description,
        price=payload.price,
        original_price=payload.original_price,
        page_count=effective_pages,
        format="PDF",
        language=payload.language,
        semester=payload.semester,
        whats_included=_encode_whats_included(payload.whats_included),
        thumbnail_key=thumb_key,
        preview_pages=encode_preview_pages(preview_keys),
        file_key=pdf_key,
        file_original_name=orig_name,
        file_size_bytes=size_bytes,
        status=payload.status,
        submitted_at=now if payload.status == ResourceStatus.IN_REVIEW.value else None,
        is_active=True,
    )
    db.add(resource)
    try:
        await db.commit()
    except BaseException:
        await db.rollback()
        await delete_resource_pdf(storage, pdf_key, owner_id=creator.id)
        raise

    await db.refresh(resource)
    response_cache.invalidate_prefix("resources:", "stores:popular")
    return _serialize_my_resource(resource, storage)


async def update_my_resource(
    db: AsyncSession,
    creator: User,
    resource_id: int,
    payload: MyResourceUpdateInput,
    storage: FileStorage,
    *,
    upload=None,
) -> MyResourceRead:
    resource = await _fetch_owned_resource(db, resource_id, creator)
    updates = payload.model_dump(exclude_unset=True)

    next_price = updates.get("price", resource.price)
    next_orig = updates.get("original_price", resource.original_price)
    if next_orig is not None and next_orig < next_price:
        raise HTTPException(422, "original_price cannot be less than price")

    if "doc_type" in updates and updates["doc_type"] is not None:
        resource.doc_type = await _resolve_fixed_doc_type(db, updates["doc_type"])

    if any(k in updates for k in ("university", "level", "subject")):
        inst_id, lvl_id, subj_id = await _resolve_academic_refs(
            db,
            creator,
            university=updates.get("university"),
            level=updates.get("level"),
            subject=updates.get("subject"),
            use_profile_defaults=False,
        )
        if "university" in updates:
            resource.institution_id = inst_id
        if "level" in updates:
            resource.study_level_id = lvl_id
        if "subject" in updates:
            resource.subject_id = subj_id

    if "status" in updates and updates["status"] is not None:
        target_status = updates["status"]
        allowed_creator_statuses = {
            ResourceStatus.DRAFT.value,
            ResourceStatus.IN_REVIEW.value,
            ResourceStatus.PUBLISHED.value,
            ResourceStatus.UNLISTED.value,
        }
        if target_status not in allowed_creator_statuses:
            raise HTTPException(
                422,
                "Invalid status. Creators can set draft, in_review, published, or unlisted.",
            )
        if target_status in {ResourceStatus.PUBLISHED.value, ResourceStatus.UNLISTED.value}:
            if resource.status not in {
                ResourceStatus.PUBLISHED.value,
                ResourceStatus.UNLISTED.value,
            }:
                raise HTTPException(
                    403,
                    "Note must be approved by admin moderation before it can be published or unlisted.",
                )
        if target_status == ResourceStatus.IN_REVIEW.value and resource.status != target_status:
            resource.submitted_at = datetime.now(UTC)
            resource.rejection_reason = None
        resource.status = target_status

    for simple_field in (
        "title",
        "course_code",
        "course_name",
        "department",
        "description",
        "price",
        "original_price",
        "page_count",
        "semester",
        "language",
    ):
        if simple_field in updates:
            setattr(resource, simple_field, updates[simple_field])

    if "whats_included" in updates:
        resource.whats_included = _encode_whats_included(updates["whats_included"])

    old_pdf_key = resource.file_key
    new_pdf_key: str | None = None
    if upload is not None:
        new_pdf_key, orig_name, size_bytes, detected_pages = await store_resource_pdf(
            storage,
            upload,
            max_bytes=settings.RESOURCE_PDF_MAX_BYTES,
            owner_id=creator.id,
        )
        resource.file_key = new_pdf_key
        resource.file_original_name = orig_name
        resource.file_size_bytes = size_bytes
        if "page_count" not in updates:
            resource.page_count = detected_pages
        pdf_bytes = await storage.get(new_pdf_key)
        thumb_key, preview_keys = await generate_resource_previews(
            storage,
            owner_id=creator.id,
            title=resource.title,
            course_code=resource.course_code,
            doc_type=resource.doc_type,
            page_count=resource.page_count,
            pdf_bytes=pdf_bytes,
        )
        resource.thumbnail_key = thumb_key
        resource.preview_pages = encode_preview_pages(preview_keys)
        if resource.status == ResourceStatus.REJECTED.value and "status" not in updates:
            resource.status = ResourceStatus.IN_REVIEW.value
            resource.submitted_at = datetime.now(UTC)
            resource.rejection_reason = None

    try:
        await db.commit()
    except BaseException:
        await db.rollback()
        if new_pdf_key:
            await delete_resource_pdf(storage, new_pdf_key, owner_id=creator.id)
        raise

    if new_pdf_key and old_pdf_key and old_pdf_key != new_pdf_key:
        await delete_resource_pdf(storage, old_pdf_key, owner_id=creator.id)

    await db.refresh(resource)
    response_cache.invalidate_prefix("resources:", "stores:popular")
    return _serialize_my_resource(resource, storage)


async def delete_my_resource(
    db: AsyncSession,
    creator: User,
    resource_id: int,
    storage: FileStorage,
) -> MyResourceDeleteRead:
    resource = await _fetch_owned_resource(db, resource_id, creator)
    slug = resource.slug

    has_purchases = (
        await db.scalar(
            select(ResourcePurchase.id).where(ResourcePurchase.resource_id == resource.id)
        )
    ) is not None

    if has_purchases or resource.sales_count > 0:
        resource.deleted_at = datetime.now(UTC)
        resource.is_active = False
        resource.status = ResourceStatus.UNLISTED.value
        await db.commit()
        response_cache.invalidate_prefix("resources:", "stores:popular")
        return MyResourceDeleteRead(
            resource_id=resource_id, slug=slug, deletion_mode="soft_deleted"
        )

    pdf_key = resource.file_key
    await db.delete(resource)
    await db.commit()
    response_cache.invalidate_prefix("resources:", "stores:popular")
    await delete_resource_pdf(storage, pdf_key, owner_id=creator.id)
    return MyResourceDeleteRead(resource_id=resource_id, slug=slug, deletion_mode="deleted")


async def generate_my_resource_download(
    db: AsyncSession, creator: User, resource_id: int
) -> MyResourceDownloadRead:
    resource = await _fetch_owned_resource(db, resource_id, creator)
    if not resource.file_key:
        raise HTTPException(404, "No master PDF uploaded for this resource")

    token = create_resource_download_token(
        creator.id,
        resource.id,
        resource.file_key,
        expires_seconds=SIGNED_DOWNLOAD_TTL_SECONDS,
    )
    filename = sanitize_pdf_filename(
        resource.file_original_name, fallback=f"{resource.slug}.pdf"
    )
    return MyResourceDownloadRead(
        resource_id=resource.id,
        slug=resource.slug,
        filename=filename,
        download_url=f"/downloads/resources/{token}",
        expires_in=SIGNED_DOWNLOAD_TTL_SECONDS,
    )


async def resolve_signed_resource_pdf(
    db: AsyncSession, token: str, storage: FileStorage
) -> tuple[bytes, str]:
    invalid = HTTPException(401, "Invalid or expired download link")
    try:
        payload = decode_resource_download_token(token)
        if payload.get("type") != "resource_download":
            raise invalid
        resource_id = int(payload["rid"])
        key_digest = str(payload["fdig"])
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        raise invalid from None

    resource = await db.scalar(
        select(StoreResource).where(
            StoreResource.id == resource_id,
            StoreResource.deleted_at.is_(None),
        )
    )
    if resource is None or not resource.file_key:
        raise HTTPException(404, "Resource file not found")

    expected_digest = hashlib.sha256(resource.file_key.encode("utf-8")).hexdigest()[:16]
    if key_digest != expected_digest:
        raise invalid

    content = await storage.get(resource.file_key)
    if content is None:
        raise HTTPException(404, "Stored PDF file could not be found")

    filename = sanitize_pdf_filename(
        resource.file_original_name, fallback=f"{resource.slug}.pdf"
    )
    return content, filename


async def login_staff_api(db: AsyncSession, payload: AdminLoginInput) -> AdminLoginRead:
    user = await authenticate_credentials(db, payload.identifier, payload.password)
    if user is None or not is_staff(user):
        raise HTTPException(401, "Invalid admin credentials or inactive staff account")

    access_token = create_admin_access_token(user.id, user.password)
    return AdminLoginRead(
        access_token=access_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        admin=AdminStaffSummaryRead(
            id=user.id,
            full_name=user.full_name,
            username=user.username,
            email=user.email,
            roles=[role.name for role in user.roles if role.is_active],
        ),
    )


async def list_moderation_queue(
    db: AsyncSession,
    actor: User,
    storage: FileStorage | None = None,
    *,
    status: str = "in_review",
    search: str | None = None,
    page: int = 1,
    limit: int = 20,
) -> ModerationQueueListData:
    cleaned_status = status.strip().lower().replace(" ", "_")
    conditions = [StoreResource.deleted_at.is_(None)]
    if cleaned_status != "all":
        if cleaned_status not in STATUS_LABEL_MAP:
            raise HTTPException(
                422,
                "Invalid moderation status filter. Use in_review, rejected, published, unlisted, draft, or all.",
            )
        conditions.append(StoreResource.status == cleaned_status)

    if search and search.strip():
        pattern = f"%{search.strip().lower()}%"
        conditions.append(
            or_(
                func.lower(StoreResource.title).like(pattern),
                func.lower(func.coalesce(StoreResource.course_code, "")).like(pattern),
                func.lower(StoreResource.slug).like(pattern),
            )
        )

    total = int(
        (await db.scalar(select(func.count(StoreResource.id)).where(*conditions))) or 0
    )

    order_clauses = (
        (
            func.coalesce(StoreResource.submitted_at, StoreResource.created_at).asc(),
            StoreResource.id.asc(),
        )
        if cleaned_status == ResourceStatus.IN_REVIEW.value
        else (StoreResource.updated_at.desc(), StoreResource.id.desc())
    )

    offset = (page - 1) * limit
    rows = list(
        (
            await db.scalars(
                select(StoreResource)
                .where(*conditions)
                .order_by(*order_clauses)
                .offset(offset)
                .limit(limit)
            )
        ).all()
    )

    items: list[ModerationQueueItemRead] = []
    for res in rows:
        base = _serialize_my_resource(res, storage)
        seller = res.seller
        profile = seller.profile
        seller_inst = profile.institution if profile else None
        review_url = None
        if res.file_key:
            token = create_resource_download_token(
                actor.id, res.id, res.file_key, expires_seconds=SIGNED_DOWNLOAD_TTL_SECONDS
            )
            review_url = f"/downloads/resources/{token}"

        items.append(
            ModerationQueueItemRead(
                **base.model_dump(),
                seller=ModerationQueueSellerRead(
                    id=seller.id,
                    full_name=seller.full_name,
                    username=seller.username,
                    email=seller.email,
                    store_name=profile.store_name if profile else None,
                    university=(
                        (seller_inst.short_name or seller_inst.name) if seller_inst else None
                    ),
                    is_verified=seller.is_verified,
                    is_profile_approved=seller.is_profile_approved,
                ),
                review_download_url=review_url,
            )
        )

    total_pages = max(1, math.ceil(total / limit)) if total > 0 else 1
    return ModerationQueueListData(
        status_filter=cleaned_status,
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        items=items,
    )


async def decide_resource_moderation(
    db: AsyncSession,
    actor: User,
    resource_id: int,
    payload: ModerationDecisionInput,
) -> ModerationDecisionRead:
    resource = await db.scalar(
        select(StoreResource).where(
            StoreResource.id == resource_id,
            StoreResource.deleted_at.is_(None),
        )
    )
    if resource is None:
        raise HTTPException(404, "Resource not found")

    if resource.status == ResourceStatus.DRAFT.value:
        raise HTTPException(400, "Draft notes must be submitted for review before moderation")

    previous_status = resource.status
    now = datetime.now(UTC)

    if payload.decision == "approve":
        resource.status = payload.target_status
        resource.is_active = True
        resource.rejection_reason = None
    else:
        resource.status = ResourceStatus.REJECTED.value
        resource.rejection_reason = (payload.reason or "").strip()

    resource.moderated_at = now
    resource.moderated_by_user_id = actor.id
    await db.commit()
    await db.refresh(resource)
    response_cache.invalidate_prefix("resources:", "stores:popular")

    score, _ = compute_moderation_progress(resource.seller, resource.status)
    return ModerationDecisionRead(
        resource_id=resource.id,
        slug=resource.slug,
        previous_status=previous_status,
        status=resource.status,
        status_label=STATUS_LABEL_MAP.get(resource.status, resource.status.title()),
        moderation_score=score,
        rejection_reason=resource.rejection_reason,
        moderated_at=now,
        moderated_by_user_id=actor.id,
    )

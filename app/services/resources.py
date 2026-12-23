from __future__ import annotations

import json
import math
import re

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import response_cache
from app.services.notifications import add_notification
from app.services.profile_completion import require_complete_profile
from app.models import (
    DocumentType,
    Institution,
    ResourceDocType,
    ResourcePurchase,
    ResourceStatus,
    StoreResource,
    StoreReview,
    StudyLevel,
    Subject,
    User,
    UserProfile,
)
from app.schemas.resources import (
    FilterFacetCountRead,
    PriceRangeRead,
    ResourceCatalogItemRead,
    ResourceCatalogListData,
    ResourceDetailRead,
    ResourceFiltersData,
    ResourcePreviewPageRead,
    ResourcePreviewRead,
    ResourceReviewCreateInput,
    ResourceReviewCreateResponseRead,
    ResourceReviewDeleteRead,
    ResourceReviewRead,
    ResourceReviewUpdateInput,
    ResourceSellerSummaryRead,
    TrendingResourcesData,
)
from app.services.storage import FileStorage
from app.services.stores import (
    _AggregatedStoreMetrics,
    _collect_store_metrics,
    _media_url,
    _public_store_conditions,
    resolve_doc_type_filters,
)

MAX_PREVIEW_PAGES = 5


def _split_filter_values(values: list[str] | None) -> list[str]:
    if not values:
        return []
    result: list[str] = []
    for raw in values:
        for part in raw.split(","):
            cleaned = part.strip()
            if cleaned:
                result.append(cleaned)
    return result


def _normalize_level_token(value: str) -> str:
    return re.sub(r"[\s_-]+", "", value.strip().lower())


def _parse_string_list(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return []
    stripped = raw.strip()
    if stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            pass
    return [line.strip() for line in stripped.splitlines() if line.strip()]


def _public_resource_conditions():
    return (
        StoreResource.is_active.is_(True),
        StoreResource.deleted_at.is_(None),
        StoreResource.status == ResourceStatus.PUBLISHED.value,
        *_public_store_conditions(),
    )


def _effective_study_level(resource: StoreResource) -> StudyLevel | None:
    if resource.study_level is not None:
        return resource.study_level
    if resource.institution is not None and resource.institution.study_level is not None:
        return resource.institution.study_level
    if resource.seller.profile is not None and resource.seller.profile.level is not None:
        return resource.seller.profile.level
    return None


def _display_level_label(level: StudyLevel | None) -> str | None:
    if level is None:
        return None
    if level.code == "olevel":
        return "O-Level"
    if level.code == "alevel":
        return "A-Level"
    if level.code == "university":
        return "University"
    if level.code == "college":
        return "College (HSC)"
    if level.code == "school":
        return "School (SSC)"
    return level.name


def _serialize_catalog_item(
    resource: StoreResource,
    store_metrics: dict[int, _AggregatedStoreMetrics],
    storage: FileStorage | None,
) -> ResourceCatalogItemRead:
    seller = resource.seller
    profile = seller.profile
    assert profile is not None

    seller_metrics = store_metrics.get(seller.id, _AggregatedStoreMetrics())
    inst = resource.institution
    uni_code = (inst.short_name or inst.name) if inst else None
    inst_full_name = inst.name if inst else None
    level = _effective_study_level(resource)

    subject_label = (
        resource.subject.name
        if resource.subject is not None
        else resource.department or resource.course_code
    )

    seller_inst = profile.institution
    seller_uni = (
        (seller_inst.short_name or seller_inst.name) if seller_inst else None
    )

    return ResourceCatalogItemRead(
        id=resource.id,
        slug=resource.slug,
        title=resource.title,
        description=resource.description,
        university=uni_code,
        institution_name=inst_full_name,
        course_code=resource.course_code,
        course_name=resource.course_name,
        department=resource.department,
        level=_display_level_label(level),
        level_code=level.code if level else None,
        subject=subject_label,
        doc_type=resource.doc_type,
        price=resource.price,
        original_price=resource.original_price,
        rating=round(float(resource.rating_avg or 0.0), 1),
        review_count=resource.reviews_count,
        sales_count=resource.sales_count,
        downloads_count=resource.downloads_count,
        page_count=resource.page_count,
        format=resource.format or "PDF",
        language=resource.language or "English",
        semester=resource.semester,
        thumbnail_url=_media_url(resource.thumbnail_key, storage),
        is_trending=bool(resource.is_trending),
        is_featured=bool(resource.is_featured),
        seller=ResourceSellerSummaryRead(
            id=seller.id,
            username=seller.username,
            store_slug=profile.store_slug or seller.username,
            store_name=profile.store_name or seller.full_name,
            avatar_url=_media_url(profile.profile_photo, storage),
            university=seller_uni,
            is_verified=bool(profile.is_store_verified),
            rating=seller_metrics.rating_avg,
            sales_count=seller_metrics.sales_count,
        ),
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


async def _fetch_public_resource_by_slug(db: AsyncSession, slug: str) -> StoreResource:
    cleaned = slug.strip()
    row = await db.scalar(
        select(StoreResource)
        .join(User, User.id == StoreResource.seller_id)
        .join(UserProfile, UserProfile.user_id == User.id)
        .where(
            StoreResource.slug == cleaned,
            *_public_resource_conditions(),
        )
    )
    if row is None:
        raise HTTPException(404, "Resource not found")
    return row


def _build_catalog_conditions(
    *,
    search: str | None = None,
    stores: list[str] | None = None,
    universities: list[str] | None = None,
    levels: list[str] | None = None,
    subjects: list[str] | None = None,
    resolved_doc_types: list[str] | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    study_levels_by_token: dict[str, int] | None = None,
) -> list:
    conditions = list(_public_resource_conditions())

    if search and search.strip():
        pattern = f"%{search.strip().lower()}%"
        conditions.append(
            or_(
                func.lower(StoreResource.title).like(pattern),
                func.lower(func.coalesce(StoreResource.description, "")).like(pattern),
                func.lower(func.coalesce(StoreResource.course_code, "")).like(pattern),
                func.lower(func.coalesce(StoreResource.course_name, "")).like(pattern),
                func.lower(func.coalesce(StoreResource.department, "")).like(pattern),
                func.lower(func.coalesce(UserProfile.store_name, "")).like(pattern),
                func.lower(User.username).like(pattern),
                func.lower(func.coalesce(Institution.name, "")).like(pattern),
                func.lower(func.coalesce(Institution.short_name, "")).like(pattern),
                func.lower(func.coalesce(Subject.name, "")).like(pattern),
            )
        )

    store_values = [v.lower() for v in _split_filter_values(stores)]
    if store_values:
        conditions.append(
            or_(
                func.lower(func.coalesce(UserProfile.store_slug, "")).in_(store_values),
                func.lower(User.username).in_(store_values),
                func.lower(func.coalesce(UserProfile.store_name, "")).in_(store_values),
            )
        )

    uni_values = [v.lower() for v in _split_filter_values(universities)]
    if uni_values:
        conditions.append(
            or_(
                func.lower(func.coalesce(Institution.slug, "")).in_(uni_values),
                func.lower(func.coalesce(Institution.short_name, "")).in_(uni_values),
                func.lower(func.coalesce(Institution.name, "")).in_(uni_values),
            )
        )

    level_values = [_normalize_level_token(v) for v in _split_filter_values(levels)]
    if level_values:
        if study_levels_by_token is not None:
            matched_ids = [
                study_levels_by_token[tok]
                for tok in level_values
                if tok in study_levels_by_token
            ]
            if not matched_ids:
                # Impossible condition guarantees empty list when user filters by unknown level
                conditions.append(StoreResource.id == -1)
            else:
                effective_level_id = func.coalesce(
                    StoreResource.study_level_id, Institution.study_level_id
                )
                conditions.append(effective_level_id.in_(matched_ids))

    subject_values = [v.lower() for v in _split_filter_values(subjects)]
    if subject_values:
        subj_clauses = [
            func.lower(func.coalesce(Subject.name, "")).in_(subject_values),
            func.lower(func.coalesce(StoreResource.department, "")).in_(subject_values),
            func.lower(func.coalesce(StoreResource.course_code, "")).in_(subject_values),
        ]
        for s_val in subject_values:
            subj_clauses.append(
                func.lower(func.coalesce(StoreResource.course_code, "")).like(f"{s_val}%")
            )
        conditions.append(or_(*subj_clauses))

    if resolved_doc_types:
        conditions.append(StoreResource.doc_type.in_(resolved_doc_types))

    if max_price is not None:
        conditions.append(StoreResource.price <= max_price)

    if min_rating is not None and min_rating > 0:
        conditions.append(StoreResource.rating_avg >= min_rating)

    return conditions


async def _load_study_level_token_map(db: AsyncSession) -> dict[str, int]:
    levels = list((await db.scalars(select(StudyLevel).where(StudyLevel.is_active.is_(True)))).all())
    mapping: dict[str, int] = {}
    for lvl in levels:
        mapping[_normalize_level_token(lvl.code)] = lvl.id
        mapping[_normalize_level_token(lvl.name)] = lvl.id
        short_label = _display_level_label(lvl)
        if short_label:
            mapping[_normalize_level_token(short_label)] = lvl.id
    return mapping


async def list_resources(
    db: AsyncSession,
    storage: FileStorage | None = None,
    *,
    search: str | None = None,
    store: list[str] | None = None,
    university: list[str] | None = None,
    level: list[str] | None = None,
    subject: list[str] | None = None,
    doc_type: list[str] | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    sort: str = "popular",
    page: int = 1,
    limit: int = 12,
) -> ResourceCatalogListData:
    level_tokens = await _load_study_level_token_map(db) if level else None
    raw_doc_types = _split_filter_values(doc_type)
    resolved_doc_types = (
        await resolve_doc_type_filters(db, raw_doc_types) if raw_doc_types else None
    )
    conditions = _build_catalog_conditions(
        search=search,
        stores=store,
        universities=university,
        levels=level,
        subjects=subject,
        resolved_doc_types=resolved_doc_types,
        max_price=max_price,
        min_rating=min_rating,
        study_levels_by_token=level_tokens,
    )

    base_from = (
        select(StoreResource)
        .join(User, User.id == StoreResource.seller_id)
        .join(UserProfile, UserProfile.user_id == User.id)
        .outerjoin(Institution, Institution.id == StoreResource.institution_id)
        .outerjoin(Subject, Subject.id == StoreResource.subject_id)
        .where(*conditions)
    )

    total = int(
        (
            await db.scalar(
                select(func.count(StoreResource.id))
                .select_from(StoreResource)
                .join(User, User.id == StoreResource.seller_id)
                .join(UserProfile, UserProfile.user_id == User.id)
                .outerjoin(Institution, Institution.id == StoreResource.institution_id)
                .outerjoin(Subject, Subject.id == StoreResource.subject_id)
                .where(*conditions)
            )
        )
        or 0
    )

    normalized_sort = sort.strip().lower().replace("-", "_")
    order_clauses = {
        "popular": (StoreResource.sales_count.desc(), StoreResource.rating_avg.desc(), StoreResource.id.desc()),
        "price_asc": (StoreResource.price.asc(), StoreResource.id.desc()),
        "price_desc": (StoreResource.price.desc(), StoreResource.id.desc()),
        "rating": (StoreResource.rating_avg.desc(), StoreResource.sales_count.desc(), StoreResource.id.desc()),
        "newest": (StoreResource.created_at.desc(), StoreResource.id.desc()),
    }.get(
        normalized_sort,
        (StoreResource.sales_count.desc(), StoreResource.rating_avg.desc(), StoreResource.id.desc()),
    )

    offset = (page - 1) * limit
    rows = list(
        (
            await db.scalars(
                base_from.order_by(*order_clauses).offset(offset).limit(limit)
            )
        ).all()
    )

    seller_ids = list({res.seller_id for res in rows})
    store_metrics = await _collect_store_metrics(db, seller_ids)
    items = [_serialize_catalog_item(res, store_metrics, storage) for res in rows]

    total_pages = max(1, math.ceil(total / limit)) if total > 0 else 1
    return ResourceCatalogListData(
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        items=items,
    )


async def list_trending_resources(
    db: AsyncSession,
    storage: FileStorage | None = None,
    *,
    limit: int = 8,
    featured_only: bool = False,
) -> TrendingResourcesData:
    conditions = list(_public_resource_conditions())
    if featured_only:
        conditions.append(
            or_(StoreResource.is_trending.is_(True), StoreResource.is_featured.is_(True))
        )

    rows = list(
        (
            await db.scalars(
                select(StoreResource)
                .join(User, User.id == StoreResource.seller_id)
                .join(UserProfile, UserProfile.user_id == User.id)
                .where(*conditions)
                .order_by(
                    StoreResource.is_trending.desc(),
                    StoreResource.is_featured.desc(),
                    StoreResource.sales_count.desc(),
                    StoreResource.rating_avg.desc(),
                    StoreResource.id.desc(),
                )
                .limit(limit)
            )
        ).all()
    )

    seller_ids = list({res.seller_id for res in rows})
    store_metrics = await _collect_store_metrics(db, seller_ids)
    items = [_serialize_catalog_item(res, store_metrics, storage) for res in rows]
    return TrendingResourcesData(total=len(items), items=items)


async def get_resource_filters_metadata(db: AsyncSession) -> ResourceFiltersData:
    active_doc_types = list(
        (
            await db.scalars(
                select(DocumentType)
                .where(DocumentType.is_active.is_(True))
                .order_by(DocumentType.sort_order.asc(), DocumentType.name.asc())
            )
        ).all()
    )
    doc_type_counts: dict[str, int] = (
        {dt.name: 0 for dt in active_doc_types}
        if active_doc_types
        else {dt.value: 0 for dt in ResourceDocType}
    )

    rows = list(
        (
            await db.scalars(
                select(StoreResource)
                .join(User, User.id == StoreResource.seller_id)
                .join(UserProfile, UserProfile.user_id == User.id)
                .where(*_public_resource_conditions())
            )
        ).all()
    )

    if not rows:
        return ResourceFiltersData(
            total_resources=0,
            price_range=PriceRangeRead(min=0, max=0),
            doc_types=[
                FilterFacetCountRead(value=name, label=name, count=count)
                for name, count in doc_type_counts.items()
            ],
        )

    prices = [res.price for res in rows]
    uni_counts: dict[str, FilterFacetCountRead] = {}
    level_counts: dict[str, FilterFacetCountRead] = {}
    subject_counts: dict[str, FilterFacetCountRead] = {}

    for res in rows:
        # Doc type
        doc_type_counts[res.doc_type] = doc_type_counts.get(res.doc_type, 0) + 1

        # Institution / university associated directly with the resource
        inst = res.institution
        if inst is not None:
            uni_key = inst.slug
            existing_uni = uni_counts.get(uni_key)
            if existing_uni is None:
                uni_counts[uni_key] = FilterFacetCountRead(
                    value=inst.slug,
                    label=inst.name,
                    short_name=inst.short_name,
                    count=1,
                )
            else:
                existing_uni.count += 1

        # Study level
        lvl = _effective_study_level(res)
        if lvl is not None:
            existing_lvl = level_counts.get(lvl.code)
            if existing_lvl is None:
                level_counts[lvl.code] = FilterFacetCountRead(
                    value=lvl.code,
                    label=_display_level_label(lvl) or lvl.name,
                    count=1,
                )
            else:
                existing_lvl.count += 1

        # Subject (fallback to department if subject_id is null)
        subj_label = (
            res.subject.name
            if res.subject is not None
            else (res.department or res.course_code)
        )
        if subj_label:
            subj_key = subj_label.lower()
            existing_subj = subject_counts.get(subj_key)
            if existing_subj is None:
                subject_counts[subj_key] = FilterFacetCountRead(
                    value=subj_label,
                    label=subj_label,
                    count=1,
                )
            else:
                existing_subj.count += 1

    return ResourceFiltersData(
        total_resources=len(rows),
        price_range=PriceRangeRead(min=min(prices), max=max(prices)),
        universities=sorted(
            uni_counts.values(), key=lambda x: (-x.count, x.label.lower())
        ),
        levels=sorted(
            level_counts.values(), key=lambda x: (-x.count, x.label.lower())
        ),
        subjects=sorted(
            subject_counts.values(), key=lambda x: (-x.count, x.label.lower())
        ),
        doc_types=[
            FilterFacetCountRead(value=k, label=k, count=v)
            for k, v in doc_type_counts.items()
        ],
    )


def _resolve_preview_urls(resource: StoreResource, storage: FileStorage | None) -> list[str]:
    raw_pages = _parse_string_list(resource.preview_pages)
    urls = [
        url
        for key in raw_pages[:MAX_PREVIEW_PAGES]
        if (url := _media_url(key, storage)) is not None
    ]
    if not urls:
        thumb = _media_url(resource.thumbnail_key, storage)
        if thumb:
            urls = [thumb]
    return urls


def _serialize_review(
    rev: StoreReview, *, reviewer_avatar_url: str | None = None
) -> ResourceReviewRead:
    return ResourceReviewRead(
        id=rev.id,
        reviewer_user_id=rev.reviewer_user_id,
        reviewer_name=rev.reviewer_name,
        reviewer_avatar_url=reviewer_avatar_url,
        reviewer_institution=rev.reviewer_institution,
        rating=rev.rating,
        comment=rev.comment,
        is_verified_purchase=rev.is_verified_purchase,
        created_at=rev.created_at,
    )


async def get_resource_detail(
    db: AsyncSession,
    slug: str,
    storage: FileStorage | None = None,
    *,
    viewer: User | None = None,
) -> ResourceDetailRead:
    resource = await _fetch_public_resource_by_slug(db, slug)

    # Related resources from same institution, subject, or course code
    related_filters = []
    if resource.institution_id is not None:
        related_filters.append(StoreResource.institution_id == resource.institution_id)
    if resource.subject_id is not None:
        related_filters.append(StoreResource.subject_id == resource.subject_id)
    if resource.course_code:
        related_filters.append(StoreResource.course_code == resource.course_code)

    related_conditions = [
        StoreResource.id != resource.id,
        *_public_resource_conditions(),
    ]
    if related_filters:
        related_conditions.append(or_(*related_filters))

    related_rows = list(
        (
            await db.scalars(
                select(StoreResource)
                .join(User, User.id == StoreResource.seller_id)
                .join(UserProfile, UserProfile.user_id == User.id)
                .where(*related_conditions)
                .order_by(StoreResource.sales_count.desc(), StoreResource.rating_avg.desc())
                .limit(4)
            )
        ).all()
    )

    seller_ids = list({resource.seller_id, *(r.seller_id for r in related_rows)})
    store_metrics = await _collect_store_metrics(db, seller_ids)
    base_item = _serialize_catalog_item(resource, store_metrics, storage)
    related_items = [
        _serialize_catalog_item(r, store_metrics, storage) for r in related_rows
    ]

    # Resource reviews (active only, newest first)
    review_rows = list(
        (
            await db.scalars(
                select(StoreReview)
                .where(
                    StoreReview.resource_id == resource.id,
                    StoreReview.is_active.is_(True),
                )
                .order_by(StoreReview.created_at.desc(), StoreReview.id.desc())
                .limit(25)
            )
        ).all()
    )

    is_purchased = False
    has_reviewed = False
    if viewer is not None:
        purchase_id = await db.scalar(
            select(ResourcePurchase.id).where(
                ResourcePurchase.buyer_user_id == viewer.id,
                ResourcePurchase.resource_id == resource.id,
                ResourcePurchase.status == "completed",
            )
        )
        is_purchased = purchase_id is not None
        existing_rev_id = await db.scalar(
            select(StoreReview.id).where(
                StoreReview.resource_id == resource.id,
                StoreReview.reviewer_user_id == viewer.id,
                StoreReview.is_active.is_(True),
            )
        )
        has_reviewed = existing_rev_id is not None

    reviewer_ids = list(
        {r.reviewer_user_id for r in review_rows if r.reviewer_user_id is not None}
    )
    reviewer_avatar_map: dict[int, str | None] = {}
    if reviewer_ids and storage is not None:
        avatar_rows = (
            await db.execute(
                select(UserProfile.user_id, UserProfile.profile_photo).where(
                    UserProfile.user_id.in_(reviewer_ids)
                )
            )
        ).all()
        reviewer_avatar_map = {
            uid: storage.url(photo_key) if photo_key else None
            for uid, photo_key in avatar_rows
        }

    return ResourceDetailRead(
        **base_item.model_dump(),
        whats_included=_parse_string_list(resource.whats_included),
        preview_pages=_resolve_preview_urls(resource, storage),
        is_purchased=is_purchased,
        has_reviewed=has_reviewed,
        reviews=[
            _serialize_review(
                rev,
                reviewer_avatar_url=(
                    reviewer_avatar_map.get(rev.reviewer_user_id)
                    if rev.reviewer_user_id is not None
                    else None
                ),
            )
            for rev in review_rows
        ],
        related_resources=related_items,
    )


async def get_resource_preview(
    db: AsyncSession,
    slug: str,
    storage: FileStorage | None = None,
) -> ResourcePreviewRead:
    resource = await _fetch_public_resource_by_slug(db, slug)
    assert resource.seller.profile is not None
    inst = resource.institution or resource.seller.profile.institution
    uni_code = (inst.short_name or inst.name) if inst else None
    store_handle = resource.seller.profile.store_slug or resource.seller.username

    urls = _resolve_preview_urls(resource, storage)
    pages = [
        ResourcePreviewPageRead(
            page_number=idx + 1,
            image_url=url,
            is_watermarked=True,
        )
        for idx, url in enumerate(urls)
    ]

    return ResourcePreviewRead(
        resource_id=resource.id,
        slug=resource.slug,
        title=resource.title,
        course_code=resource.course_code,
        university=uni_code,
        total_pages=resource.page_count or len(pages),
        preview_count=len(pages),
        watermark_text=f"NOTOLOOP PREVIEW · @{store_handle}",
        pages=pages,
    )


async def create_resource_review(
    db: AsyncSession,
    slug: str,
    payload: ResourceReviewCreateInput,
    *,
    buyer: User,
    storage: FileStorage | None = None,
) -> ResourceReviewCreateResponseRead:
    require_complete_profile(buyer, "leave resource reviews")
    resource = await _fetch_public_resource_by_slug(db, slug)

    if resource.seller_id == buyer.id:
        raise HTTPException(400, "You cannot review your own resource")

    purchase = await db.scalar(
        select(ResourcePurchase).where(
            ResourcePurchase.buyer_user_id == buyer.id,
            ResourcePurchase.resource_id == resource.id,
            ResourcePurchase.status == "completed",
        )
    )
    if purchase is None:
        raise HTTPException(
            403,
            "Only verified buyers who purchased this resource can submit a review",
        )

    existing_review = await db.scalar(
        select(StoreReview).where(
            StoreReview.resource_id == resource.id,
            StoreReview.reviewer_user_id == buyer.id,
            StoreReview.is_active.is_(True),
        )
    )
    if existing_review is not None:
        raise HTTPException(409, "You have already submitted a review for this resource")

    buyer_inst = buyer.profile.institution if buyer.profile else None
    reviewer_institution = (
        (buyer_inst.short_name or buyer_inst.name) if buyer_inst else None
    )

    review = StoreReview(
        store_owner_id=resource.seller_id,
        reviewer_user_id=buyer.id,
        resource_id=resource.id,
        reviewer_name=buyer.full_name,
        reviewer_institution=reviewer_institution,
        resource_title=resource.title,
        rating=payload.rating,
        comment=payload.comment,
        is_verified_purchase=True,
        is_active=True,
    )
    db.add(review)
    await db.flush()

    agg_row = (
        await db.execute(
            select(
                func.count(StoreReview.id),
                func.coalesce(func.avg(StoreReview.rating), 0.0),
            ).where(
                StoreReview.resource_id == resource.id,
                StoreReview.is_active.is_(True),
            )
        )
    ).one()
    reviews_count = int(agg_row[0] or 0)
    rating_avg = round(float(agg_row[1] or 0.0), 1)

    resource.reviews_count = reviews_count
    resource.rating_avg = rating_avg

    add_notification(
        db,
        user_id=resource.seller_id,
        actor_user_id=buyer.id,
        kind="note_review",
        title="New Resource Review",
        message=f'{buyer.full_name} rated "{resource.title}" {payload.rating}★.',
        link=f"/resources/{resource.slug}#reviews",
    )
    await db.commit()
    await db.refresh(review)
    response_cache.invalidate_prefix("resources:", "stores:popular")

    buyer_avatar_url = (
        storage.url(buyer.profile.profile_photo)
        if storage is not None and buyer.profile and buyer.profile.profile_photo
        else None
    )
    return ResourceReviewCreateResponseRead(
        resource_slug=resource.slug,
        rating_avg=rating_avg,
        reviews_count=reviews_count,
        review=_serialize_review(review, reviewer_avatar_url=buyer_avatar_url),
    )


async def _recompute_resource_review_stats(
    db: AsyncSession, resource: StoreResource
) -> tuple[int, float]:
    agg_row = (
        await db.execute(
            select(
                func.count(StoreReview.id),
                func.coalesce(func.avg(StoreReview.rating), 0.0),
            ).where(
                StoreReview.resource_id == resource.id,
                StoreReview.is_active.is_(True),
            )
        )
    ).one()
    reviews_count = int(agg_row[0] or 0)
    rating_avg = round(float(agg_row[1] or 0.0), 1)
    resource.reviews_count = reviews_count
    resource.rating_avg = rating_avg
    return reviews_count, rating_avg


async def update_resource_review(
    db: AsyncSession,
    slug: str,
    review_id: int,
    payload: ResourceReviewUpdateInput,
    *,
    reviewer: User,
    storage: FileStorage | None = None,
) -> ResourceReviewCreateResponseRead:
    resource = await _fetch_public_resource_by_slug(db, slug)
    review = await db.scalar(
        select(StoreReview).where(
            StoreReview.id == review_id,
            StoreReview.resource_id == resource.id,
            StoreReview.is_active.is_(True),
        )
    )
    if review is None:
        raise HTTPException(404, "Review not found")
    if review.reviewer_user_id != reviewer.id:
        raise HTTPException(403, "You can only edit your own reviews")

    if payload.rating is not None:
        review.rating = payload.rating
    if payload.comment is not None:
        review.comment = payload.comment

    await db.flush()
    reviews_count, rating_avg = await _recompute_resource_review_stats(db, resource)
    await db.commit()
    await db.refresh(review)
    response_cache.invalidate_prefix("resources:", "stores:popular")
    reviewer_avatar_url = (
        storage.url(reviewer.profile.profile_photo)
        if storage is not None and reviewer.profile and reviewer.profile.profile_photo
        else None
    )
    return ResourceReviewCreateResponseRead(
        resource_slug=resource.slug,
        rating_avg=rating_avg,
        reviews_count=reviews_count,
        review=_serialize_review(review, reviewer_avatar_url=reviewer_avatar_url),
    )


async def delete_resource_review(
    db: AsyncSession,
    slug: str,
    review_id: int,
    *,
    reviewer: User,
) -> ResourceReviewDeleteRead:
    resource = await _fetch_public_resource_by_slug(db, slug)
    review = await db.scalar(
        select(StoreReview).where(
            StoreReview.id == review_id,
            StoreReview.resource_id == resource.id,
            StoreReview.is_active.is_(True),
        )
    )
    if review is None:
        raise HTTPException(404, "Review not found")
    if review.reviewer_user_id != reviewer.id:
        raise HTTPException(403, "You can only delete your own reviews")

    review.is_active = False
    await db.flush()
    reviews_count, rating_avg = await _recompute_resource_review_stats(db, resource)
    await db.commit()
    response_cache.invalidate_prefix("resources:", "stores:popular")
    return ResourceReviewDeleteRead(
        resource_slug=resource.slug,
        review_id=review.id,
        rating_avg=rating_avg,
        reviews_count=reviews_count,
    )

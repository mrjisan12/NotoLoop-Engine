from __future__ import annotations

import logging
import math
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import response_cache
from app.models import (
    DocumentType,
    Institution,
    ResourceDocType,
    ResourcePurchase,
    ResourceStatus,
    StoreFollow,
    StoreMessage,
    StoreResource,
    StoreReview,
    StudyLevel,
    User,
    UserProfile,
    UserStatus,
)
from app.repositories.users import user_query
from app.services.notifications import add_notification
from app.services.profile_completion import require_complete_profile
from app.schemas.stores import (
    AllStoresListData,
    PopularStoresListData,
    StoreCardRead,
    StoreFollowStateRead,
    StoreMessageCreateInput,
    StoreMessageRead,
    StoreProfilePublicRead,
    StoreResourceListData,
    StoreResourceRead,
    StoreReviewCreateInput,
    StoreReviewListData,
    StoreReviewMutationResponseRead,
    StoreReviewRead,
    StoreReviewsSummaryRead,
    StoreReviewUpdateInput,
)
from app.services.email import EmailSender, send_store_inquiry_email
from app.services.storage import FileStorage

logger = logging.getLogger(__name__)

# Maps frontend filter tabs and singular/plural variants to stored doc_type values.
DOC_TYPE_FILTER_MAP: dict[str, tuple[str, ...]] = {
    "notes": (ResourceDocType.NOTES.value,),
    "note": (ResourceDocType.NOTES.value,),
    "question banks": (ResourceDocType.QUESTION_BANK.value, ResourceDocType.PAST_PAPER.value),
    "question_banks": (ResourceDocType.QUESTION_BANK.value, ResourceDocType.PAST_PAPER.value),
    "question bank": (ResourceDocType.QUESTION_BANK.value,),
    "question_bank": (ResourceDocType.QUESTION_BANK.value,),
    "past paper": (ResourceDocType.PAST_PAPER.value,),
    "past papers": (ResourceDocType.PAST_PAPER.value,),
    "past_paper": (ResourceDocType.PAST_PAPER.value,),
    "guides": (ResourceDocType.STUDY_GUIDE.value, ResourceDocType.FORMULA_SHEET.value),
    "guide": (ResourceDocType.STUDY_GUIDE.value, ResourceDocType.FORMULA_SHEET.value),
    "study guide": (ResourceDocType.STUDY_GUIDE.value,),
    "study guides": (ResourceDocType.STUDY_GUIDE.value,),
    "study_guide": (ResourceDocType.STUDY_GUIDE.value,),
    "formula sheet": (ResourceDocType.FORMULA_SHEET.value,),
    "formula sheets": (ResourceDocType.FORMULA_SHEET.value,),
    "formula_sheet": (ResourceDocType.FORMULA_SHEET.value,),
}


async def resolve_doc_type_filters(db: AsyncSession, raw_values: list[str]) -> list[str]:
    """Resolve user-supplied doc_type filters against static aliases and active DocumentTypes."""
    active_types = list(
        (
            await db.scalars(
                select(DocumentType)
                .where(DocumentType.is_active.is_(True))
                .order_by(DocumentType.sort_order.asc(), DocumentType.name.asc())
            )
        ).all()
    )
    dynamic_map: dict[str, str] = {}
    for dt in active_types:
        dynamic_map[dt.name.lower()] = dt.name
        dynamic_map[dt.slug.lower()] = dt.name

    resolved: list[str] = []
    for raw_dt in raw_values:
        key = raw_dt.strip().lower()
        if not key or key in {"all", "overview"}:
            continue
        mapped = DOC_TYPE_FILTER_MAP.get(key)
        if mapped is None:
            dyn_match = dynamic_map.get(key)
            if dyn_match is None:
                raise HTTPException(
                    422,
                    "Invalid doc_type filter. Use Notes, Question Banks, Guides, Question Bank, Past Paper, Study Guide, or Formula Sheet.",
                )
            mapped = (dyn_match,)
        for item in mapped:
            if item not in resolved:
                resolved.append(item)
    return resolved


@dataclass(slots=True)
class _AggregatedStoreMetrics:
    resources_count: int = 0
    sales_count: int = 0
    rating_avg: float = 0.0
    review_count: int = 0
    followers_count: int = 0


def _public_store_conditions():
    return (
        User.is_active.is_(True),
        User.status == UserStatus.ACTIVE,
        User.is_verified.is_(True),
        UserProfile.has_store.is_(True),
        UserProfile.is_store_published.is_(True),
        UserProfile.store_slug.is_not(None),
        UserProfile.store_name.is_not(None),
    )


def _media_url(key: str | None, storage: FileStorage | None) -> str | None:
    if not key:
        return None
    if key.startswith(("http://", "https://", "/")):
        return key
    return storage.url(key) if storage is not None else key


def _parse_focus_courses(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


async def _collect_store_metrics(
    db: AsyncSession, seller_ids: list[int]
) -> dict[int, _AggregatedStoreMetrics]:
    metrics: dict[int, _AggregatedStoreMetrics] = {sid: _AggregatedStoreMetrics() for sid in seller_ids}
    if not seller_ids:
        return metrics

    resource_rows = await db.execute(
        select(
            StoreResource.seller_id,
            func.count(StoreResource.id),
            func.coalesce(func.sum(StoreResource.sales_count), 0),
        )
        .where(
            StoreResource.seller_id.in_(seller_ids),
            StoreResource.is_active.is_(True),
            StoreResource.deleted_at.is_(None),
            StoreResource.status == ResourceStatus.PUBLISHED.value,
        )
        .group_by(StoreResource.seller_id)
    )
    for seller_id, res_count, sales_total in resource_rows.all():
        entry = metrics[seller_id]
        entry.resources_count = int(res_count or 0)
        entry.sales_count = int(sales_total or 0)

    review_rows = await db.execute(
        select(
            StoreReview.store_owner_id,
            func.count(StoreReview.id),
            func.coalesce(func.avg(StoreReview.rating), 0.0),
        )
        .where(
            StoreReview.store_owner_id.in_(seller_ids),
            StoreReview.is_active.is_(True),
        )
        .group_by(StoreReview.store_owner_id)
    )
    for seller_id, rev_count, avg_rating in review_rows.all():
        entry = metrics[seller_id]
        entry.review_count = int(rev_count or 0)
        entry.rating_avg = round(float(avg_rating or 0.0), 1)

    follower_rows = await db.execute(
        select(StoreFollow.store_owner_id, func.count(StoreFollow.id))
        .where(StoreFollow.store_owner_id.in_(seller_ids))
        .group_by(StoreFollow.store_owner_id)
    )
    for seller_id, followers_count in follower_rows.all():
        metrics[seller_id].followers_count = int(followers_count or 0)

    return metrics


def _serialize_store_card(
    user: User, metrics: _AggregatedStoreMetrics, storage: FileStorage | None
) -> StoreCardRead:
    profile = user.profile
    assert profile is not None
    handle = profile.store_slug or user.username
    return StoreCardRead(
        id=user.id,
        username=handle,
        store_slug=profile.store_slug or user.username,
        store_name=profile.store_name or user.full_name,
        tagline=profile.store_tagline,
        bio=profile.store_bio or profile.bio,
        avatar_url=_media_url(profile.profile_photo, storage),
        banner_url=_media_url(profile.store_banner, storage),
        is_verified=bool(user.is_profile_approved and (profile.is_store_verified or profile.has_store)),
        study_level=profile.study_level,
        university=profile.institution.name if profile.institution else None,
        institution_short_name=profile.institution.short_name if profile.institution else None,
        department=profile.department,
        year_level=profile.academic_year,
        rating=metrics.rating_avg,
        review_count=metrics.review_count,
        sales_count=metrics.sales_count,
        resources_count=metrics.resources_count,
        followers_count=metrics.followers_count,
    )


async def _resolve_public_store_user(db: AsyncSession, username: str) -> User:
    cleaned = username.strip().lstrip("@").lower()
    if not cleaned:
        raise HTTPException(404, "Store not found")

    stmt = (
        user_query()
        .join(UserProfile, UserProfile.user_id == User.id)
        .where(
            *_public_store_conditions(),
            or_(
                func.lower(UserProfile.store_slug) == cleaned,
                func.lower(User.username) == cleaned,
            ),
        )
    )
    user = await db.scalar(stmt)
    if user is None or user.profile is None:
        raise HTTPException(404, "Store not found")
    return user


async def _fetch_filtered_store_cards(
    db: AsyncSession,
    storage: FileStorage | None = None,
    *,
    study_level: str | None = None,
    institution: str | None = None,
    search: str | None = None,
    sort: str = "popular",
) -> list[StoreCardRead]:
    stmt = (
        user_query()
        .join(UserProfile, UserProfile.user_id == User.id)
        .outerjoin(StudyLevel, UserProfile.study_level_id == StudyLevel.id)
        .outerjoin(Institution, UserProfile.institution_id == Institution.id)
        .where(*_public_store_conditions())
    )

    if study_level and study_level.strip():
        stmt = stmt.where(func.lower(StudyLevel.code) == study_level.strip().lower())

    if institution and institution.strip():
        inst_q = institution.strip().lower()
        stmt = stmt.where(
            or_(
                func.lower(Institution.slug) == inst_q,
                func.lower(Institution.short_name) == inst_q,
                func.lower(Institution.name).contains(inst_q),
            )
        )

    if search and search.strip():
        pattern = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(UserProfile.store_name).like(pattern),
                func.lower(UserProfile.store_slug).like(pattern),
                func.lower(User.full_name).like(pattern),
                func.lower(User.username).like(pattern),
                func.lower(UserProfile.department).like(pattern),
                func.lower(Institution.name).like(pattern),
            )
        )

    sellers = list((await db.scalars(stmt)).all())
    seller_ids = [seller.id for seller in sellers]
    metrics_map = await _collect_store_metrics(db, seller_ids)
    cards = [
        _serialize_store_card(seller, metrics_map[seller.id], storage) for seller in sellers
    ]
    seller_created_map = {seller.id: seller.created_at for seller in sellers}

    sort_key = (sort or "popular").strip().lower()
    if sort_key == "rating":
        cards.sort(key=lambda c: (c.rating, c.review_count, c.sales_count), reverse=True)
    elif sort_key == "sales":
        cards.sort(key=lambda c: (c.sales_count, c.resources_count, c.rating), reverse=True)
    elif sort_key == "newest":
        cards.sort(key=lambda c: (seller_created_map[c.id], c.id), reverse=True)
    else:
        cards.sort(
            key=lambda c: (
                c.is_verified,
                c.rating,
                c.sales_count,
                c.followers_count,
                c.resources_count,
            ),
            reverse=True,
        )
    return cards


async def list_popular_stores(
    db: AsyncSession,
    storage: FileStorage | None = None,
    *,
    study_level: str | None = None,
    institution: str | None = None,
    search: str | None = None,
    limit: int = 12,
) -> PopularStoresListData:
    cards = await _fetch_filtered_store_cards(
        db,
        storage,
        study_level=study_level,
        institution=institution,
        search=search,
        sort="popular",
    )
    return PopularStoresListData(total=len(cards), items=cards[:limit])


async def list_all_stores(
    db: AsyncSession,
    storage: FileStorage | None = None,
    *,
    study_level: str | None = None,
    institution: str | None = None,
    search: str | None = None,
    sort: str = "popular",
    page: int = 1,
    limit: int = 12,
) -> AllStoresListData:
    cards = await _fetch_filtered_store_cards(
        db,
        storage,
        study_level=study_level,
        institution=institution,
        search=search,
        sort=sort,
    )
    total = len(cards)
    pages = max(1, (total + limit - 1) // limit)
    offset = (page - 1) * limit
    return AllStoresListData(
        total=total,
        page=page,
        limit=limit,
        pages=pages,
        items=cards[offset : offset + limit],
    )


async def get_public_store_profile(
    db: AsyncSession,
    username: str,
    storage: FileStorage | None = None,
    *,
    viewer: User | None = None,
) -> StoreProfilePublicRead:
    seller = await _resolve_public_store_user(db, username)
    metrics_map = await _collect_store_metrics(db, [seller.id])
    metrics = metrics_map[seller.id]
    base_card = _serialize_store_card(seller, metrics, storage)

    is_following = False
    if viewer is not None:
        existing = await db.scalar(
            select(StoreFollow.id).where(
                StoreFollow.store_owner_id == seller.id,
                StoreFollow.follower_user_id == viewer.id,
            )
        )
        is_following = existing is not None

    # Compute grouped counts matching Aurora's StoreContentTabs
    raw_counts = await db.execute(
        select(StoreResource.doc_type, func.count(StoreResource.id))
        .where(
            StoreResource.seller_id == seller.id,
            StoreResource.is_active.is_(True),
            StoreResource.deleted_at.is_(None),
            StoreResource.status == ResourceStatus.PUBLISHED.value,
        )
        .group_by(StoreResource.doc_type)
    )
    by_type = {doc_type: int(cnt) for doc_type, cnt in raw_counts.all()}
    doc_type_counts = {
        "all": sum(by_type.values()),
        "notes": by_type.get(ResourceDocType.NOTES.value, 0),
        "question_banks": (
            by_type.get(ResourceDocType.QUESTION_BANK.value, 0)
            + by_type.get(ResourceDocType.PAST_PAPER.value, 0)
        ),
        "guides": (
            by_type.get(ResourceDocType.STUDY_GUIDE.value, 0)
            + by_type.get(ResourceDocType.FORMULA_SHEET.value, 0)
        ),
        "reviews": metrics.review_count,
    }

    profile = seller.profile
    assert profile is not None
    return StoreProfilePublicRead(
        **base_card.model_dump(),
        owner_name=seller.full_name,
        focus_courses=_parse_focus_courses(profile.focus_courses),
        is_following=is_following,
        doc_type_counts=doc_type_counts,
        joined_at=seller.created_at,
    )


async def list_store_resources(
    db: AsyncSession,
    username: str,
    storage: FileStorage | None = None,
    *,
    doc_type: str | None = None,
    search: str | None = None,
    sort: str = "newest",
    page: int = 1,
    limit: int = 12,
) -> StoreResourceListData:
    seller = await _resolve_public_store_user(db, username)
    assert seller.profile is not None
    store_handle = seller.profile.store_slug or seller.username

    conditions = [
        StoreResource.seller_id == seller.id,
        StoreResource.is_active.is_(True),
        StoreResource.deleted_at.is_(None),
        StoreResource.status == ResourceStatus.PUBLISHED.value,
    ]

    normalized_doc_type: str | None = None
    if doc_type and doc_type.strip():
        resolved_doc_types = await resolve_doc_type_filters(db, [doc_type])
        if resolved_doc_types:
            normalized_doc_type = doc_type.strip()
            conditions.append(StoreResource.doc_type.in_(resolved_doc_types))

    if search and search.strip():
        pattern = f"%{search.strip().lower()}%"
        conditions.append(
            or_(
                func.lower(StoreResource.title).like(pattern),
                func.lower(StoreResource.course_code).like(pattern),
                func.lower(StoreResource.course_name).like(pattern),
                func.lower(StoreResource.department).like(pattern),
            )
        )

    total = int(
        (await db.scalar(select(func.count(StoreResource.id)).where(*conditions))) or 0
    )

    order_clauses = {
        "popular": (StoreResource.sales_count.desc(), StoreResource.id.desc()),
        "price_asc": (StoreResource.price.asc(), StoreResource.id.desc()),
        "price_desc": (StoreResource.price.desc(), StoreResource.id.desc()),
        "rating": (StoreResource.rating_avg.desc(), StoreResource.sales_count.desc()),
    }.get(sort, (StoreResource.created_at.desc(), StoreResource.id.desc()))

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

    items = [
        StoreResourceRead(
            id=res.id,
            slug=res.slug,
            title=res.title,
            course_code=res.course_code,
            course_name=res.course_name,
            department=res.department,
            doc_type=res.doc_type,
            description=res.description,
            price=res.price,
            original_price=res.original_price,
            page_count=res.page_count,
            thumbnail_url=_media_url(res.thumbnail_key, storage),
            sales_count=res.sales_count,
            downloads_count=res.downloads_count,
            rating=round(float(res.rating_avg or 0.0), 1),
            review_count=res.reviews_count,
            created_at=res.created_at,
        )
        for res in rows
    ]

    total_pages = max(1, math.ceil(total / limit)) if total > 0 else 1
    return StoreResourceListData(
        store_username=store_handle,
        doc_type=normalized_doc_type,
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        items=items,
    )


async def list_store_reviews(
    db: AsyncSession,
    username: str,
    *,
    page: int = 1,
    limit: int = 10,
    storage: FileStorage | None = None,
) -> StoreReviewListData:
    seller = await _resolve_public_store_user(db, username)
    assert seller.profile is not None
    store_handle = seller.profile.store_slug or seller.username

    base_conditions = (
        StoreReview.store_owner_id == seller.id,
        StoreReview.is_active.is_(True),
    )

    all_ratings_rows = await db.execute(
        select(StoreReview.rating, func.count(StoreReview.id))
        .where(*base_conditions)
        .group_by(StoreReview.rating)
    )
    breakdown = {star: 0 for star in (5, 4, 3, 2, 1)}
    total_reviews = 0
    rating_sum = 0
    positive_count = 0
    for rating_val, cnt in all_ratings_rows.all():
        star = int(rating_val)
        count_int = int(cnt)
        if star in breakdown:
            breakdown[star] += count_int
        total_reviews += count_int
        rating_sum += star * count_int
        if star >= 4:
            positive_count += count_int

    avg_rating = round(rating_sum / total_reviews, 1) if total_reviews > 0 else 0.0
    positive_pct = round((positive_count / total_reviews) * 100) if total_reviews > 0 else 0

    offset = (page - 1) * limit
    reviews = list(
        (
            await db.scalars(
                select(StoreReview)
                .where(*base_conditions)
                .order_by(StoreReview.created_at.desc(), StoreReview.id.desc())
                .offset(offset)
                .limit(limit)
            )
        ).all()
    )

    reviewer_ids = list(
        {rev.reviewer_user_id for rev in reviews if rev.reviewer_user_id is not None}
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

    items = [
        StoreReviewRead(
            id=rev.id,
            reviewer_user_id=rev.reviewer_user_id,
            reviewer_name=rev.reviewer_name,
            reviewer_avatar_url=(
                reviewer_avatar_map.get(rev.reviewer_user_id)
                if rev.reviewer_user_id is not None
                else None
            ),
            reviewer_institution=rev.reviewer_institution,
            resource_id=rev.resource_id,
            resource_title=rev.resource_title or (rev.resource.title if rev.resource else None),
            rating=rev.rating,
            comment=rev.comment,
            is_verified_purchase=rev.is_verified_purchase,
            created_at=rev.created_at,
        )
        for rev in reviews
    ]

    total_pages = max(1, math.ceil(total_reviews / limit)) if total_reviews > 0 else 1
    return StoreReviewListData(
        store_username=store_handle,
        summary=StoreReviewsSummaryRead(
            average_rating=avg_rating,
            total_reviews=total_reviews,
            positive_percentage=positive_pct,
            rating_breakdown=breakdown,
        ),
        total=total_reviews,
        page=page,
        limit=limit,
        total_pages=total_pages,
        items=items,
    )


async def _build_store_reviews_summary(
    db: AsyncSession, seller_id: int
) -> StoreReviewsSummaryRead:
    all_ratings_rows = await db.execute(
        select(StoreReview.rating, func.count(StoreReview.id))
        .where(StoreReview.store_owner_id == seller_id, StoreReview.is_active.is_(True))
        .group_by(StoreReview.rating)
    )
    breakdown = {star: 0 for star in (5, 4, 3, 2, 1)}
    total_reviews = 0
    rating_sum = 0
    positive_count = 0
    for rating_val, cnt in all_ratings_rows.all():
        star = int(rating_val)
        count_int = int(cnt)
        if star in breakdown:
            breakdown[star] += count_int
        total_reviews += count_int
        rating_sum += star * count_int
        if star >= 4:
            positive_count += count_int
    avg_rating = round(rating_sum / total_reviews, 1) if total_reviews > 0 else 0.0
    positive_pct = round((positive_count / total_reviews) * 100) if total_reviews > 0 else 0
    return StoreReviewsSummaryRead(
        average_rating=avg_rating,
        total_reviews=total_reviews,
        positive_percentage=positive_pct,
        rating_breakdown=breakdown,
    )


def _serialize_store_review(
    rev: StoreReview, *, reviewer_avatar_url: str | None = None
) -> StoreReviewRead:
    return StoreReviewRead(
        id=rev.id,
        reviewer_user_id=rev.reviewer_user_id,
        reviewer_name=rev.reviewer_name,
        reviewer_avatar_url=reviewer_avatar_url,
        reviewer_institution=rev.reviewer_institution,
        resource_id=rev.resource_id,
        resource_title=rev.resource_title or (rev.resource.title if rev.resource else None),
        rating=rev.rating,
        comment=rev.comment,
        is_verified_purchase=rev.is_verified_purchase,
        created_at=rev.created_at,
    )


async def create_store_review(
    db: AsyncSession,
    username: str,
    payload: StoreReviewCreateInput,
    *,
    reviewer: User,
    storage: FileStorage | None = None,
) -> StoreReviewMutationResponseRead:
    require_complete_profile(reviewer, "leave store reviews")
    seller = await _resolve_public_store_user(db, username)
    if seller.id == reviewer.id:
        raise HTTPException(400, "You cannot review your own store")
    assert seller.profile is not None
    store_handle = seller.profile.store_slug or seller.username

    existing = await db.scalar(
        select(StoreReview).where(
            StoreReview.store_owner_id == seller.id,
            StoreReview.reviewer_user_id == reviewer.id,
            StoreReview.resource_id.is_(None),
            StoreReview.is_active.is_(True),
        )
    )
    if existing is not None:
        raise HTTPException(409, "You have already reviewed this store")

    has_bought = (
        await db.scalar(
            select(ResourcePurchase.id)
            .join(StoreResource, StoreResource.id == ResourcePurchase.resource_id)
            .where(
                ResourcePurchase.buyer_user_id == reviewer.id,
                ResourcePurchase.status == "completed",
                StoreResource.seller_id == seller.id,
            )
            .limit(1)
        )
    ) is not None

    buyer_inst = reviewer.profile.institution if reviewer.profile else None
    reviewer_institution = (buyer_inst.short_name or buyer_inst.name) if buyer_inst else None

    review = StoreReview(
        store_owner_id=seller.id,
        reviewer_user_id=reviewer.id,
        resource_id=None,
        reviewer_name=reviewer.full_name,
        reviewer_institution=reviewer_institution,
        resource_title=None,
        rating=payload.rating,
        comment=payload.comment,
        is_verified_purchase=has_bought,
        is_active=True,
    )
    db.add(review)
    add_notification(
        db,
        user_id=seller.id,
        actor_user_id=reviewer.id,
        kind="store_review",
        title="New Store Review",
        message=f"{reviewer.full_name} left a {payload.rating}★ review on your store.",
        link=f"/stores/{store_handle}#store-reviews",
    )
    await db.commit()
    await db.refresh(review)
    response_cache.invalidate_prefix("stores:popular", "resources:")
    summary = await _build_store_reviews_summary(db, seller.id)
    reviewer_avatar_url = (
        storage.url(reviewer.profile.profile_photo)
        if storage is not None and reviewer.profile and reviewer.profile.profile_photo
        else None
    )
    return StoreReviewMutationResponseRead(
        store_username=store_handle,
        summary=summary,
        review=_serialize_store_review(review, reviewer_avatar_url=reviewer_avatar_url),
    )


async def update_store_review(
    db: AsyncSession,
    username: str,
    review_id: int,
    payload: StoreReviewUpdateInput,
    *,
    reviewer: User,
    storage: FileStorage | None = None,
) -> StoreReviewMutationResponseRead:
    seller = await _resolve_public_store_user(db, username)
    assert seller.profile is not None
    store_handle = seller.profile.store_slug or seller.username

    review = await db.scalar(
        select(StoreReview).where(
            StoreReview.id == review_id,
            StoreReview.store_owner_id == seller.id,
            StoreReview.is_active.is_(True),
        )
    )
    if review is None:
        raise HTTPException(404, "Store review not found")
    if review.reviewer_user_id != reviewer.id:
        raise HTTPException(403, "You can only edit your own store reviews")

    if payload.rating is not None:
        review.rating = payload.rating
    if payload.comment is not None:
        review.comment = payload.comment

    await db.commit()
    await db.refresh(review)
    response_cache.invalidate_prefix("stores:popular", "resources:")
    summary = await _build_store_reviews_summary(db, seller.id)
    reviewer_avatar_url = (
        storage.url(reviewer.profile.profile_photo)
        if storage is not None and reviewer.profile and reviewer.profile.profile_photo
        else None
    )
    return StoreReviewMutationResponseRead(
        store_username=store_handle,
        summary=summary,
        review=_serialize_store_review(review, reviewer_avatar_url=reviewer_avatar_url),
    )


async def delete_store_review(
    db: AsyncSession,
    username: str,
    review_id: int,
    *,
    reviewer: User,
) -> StoreReviewsSummaryRead:
    seller = await _resolve_public_store_user(db, username)
    review = await db.scalar(
        select(StoreReview).where(
            StoreReview.id == review_id,
            StoreReview.store_owner_id == seller.id,
            StoreReview.is_active.is_(True),
        )
    )
    if review is None:
        raise HTTPException(404, "Store review not found")
    if review.reviewer_user_id != reviewer.id:
        raise HTTPException(403, "You can only delete your own store reviews")

    review.is_active = False
    await db.commit()
    response_cache.invalidate_prefix("stores:popular", "resources:")
    return await _build_store_reviews_summary(db, seller.id)


async def follow_store(
    db: AsyncSession, username: str, follower: User
) -> tuple[StoreFollowStateRead, bool]:
    require_complete_profile(follower, "follow stores")
    seller = await _resolve_public_store_user(db, username)
    assert seller.profile is not None
    if seller.id == follower.id:
        raise HTTPException(400, "You cannot follow your own store")

    existing = await db.scalar(
        select(StoreFollow).where(
            StoreFollow.store_owner_id == seller.id,
            StoreFollow.follower_user_id == follower.id,
        )
    )
    created = False
    if existing is None:
        db.add(StoreFollow(store_owner_id=seller.id, follower_user_id=follower.id))
        store_handle = seller.profile.store_slug or seller.username
        add_notification(
            db,
            user_id=seller.id,
            actor_user_id=follower.id,
            kind="store_follow",
            title="New Store Follower",
            message=f"{follower.full_name} started following your store.",
            link=f"/stores/{store_handle}",
        )
        await db.commit()
        created = True

    followers_count = int(
        (
            await db.scalar(
                select(func.count(StoreFollow.id)).where(
                    StoreFollow.store_owner_id == seller.id
                )
            )
        )
        or 0
    )
    return (
        StoreFollowStateRead(
            store_username=seller.profile.store_slug or seller.username,
            is_following=True,
            followers_count=followers_count,
        ),
        created,
    )


async def unfollow_store(
    db: AsyncSession, username: str, follower: User
) -> StoreFollowStateRead:
    seller = await _resolve_public_store_user(db, username)
    assert seller.profile is not None

    existing = await db.scalar(
        select(StoreFollow).where(
            StoreFollow.store_owner_id == seller.id,
            StoreFollow.follower_user_id == follower.id,
        )
    )
    if existing is not None:
        await db.delete(existing)
        await db.commit()

    followers_count = int(
        (
            await db.scalar(
                select(func.count(StoreFollow.id)).where(
                    StoreFollow.store_owner_id == seller.id
                )
            )
        )
        or 0
    )
    return StoreFollowStateRead(
        store_username=seller.profile.store_slug or seller.username,
        is_following=False,
        followers_count=followers_count,
    )


async def send_store_message(
    db: AsyncSession,
    username: str,
    payload: StoreMessageCreateInput,
    *,
    sender: User,
    email_sender: EmailSender | None = None,
) -> StoreMessageRead:
    seller = await _resolve_public_store_user(db, username)
    assert seller.profile is not None
    if sender.id == seller.id:
        raise HTTPException(400, "You cannot send an inquiry to your own store")

    resolved_name = (payload.sender_name or sender.full_name).strip()
    resolved_email = (payload.sender_email or sender.email).strip().lower()

    msg = StoreMessage(
        store_owner_id=seller.id,
        sender_user_id=sender.id,
        sender_name=resolved_name,
        sender_email=resolved_email,
        subject=payload.subject or f"Inquiry for {seller.profile.store_name}",
        message=payload.message,
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)

    if email_sender is not None:
        try:
            await send_store_inquiry_email(
                email_sender,
                to_email=seller.email,
                store_name=seller.profile.store_name or seller.full_name,
                sender_name=msg.sender_name,
                sender_email=msg.sender_email,
                subject_line=msg.subject or "New Store Inquiry",
                message_body=msg.message,
            )
        except HTTPException:
            logger.warning("Store inquiry saved (#%s) but email notification failed.", msg.id)

    return StoreMessageRead(
        id=msg.id,
        store_username=seller.profile.store_slug or seller.username,
        store_name=seller.profile.store_name or seller.full_name,
        sender_name=msg.sender_name,
        sender_email=msg.sender_email,
        subject=msg.subject,
        message=msg.message,
        created_at=msg.created_at,
    )

import re

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import response_cache
from app.models import DocumentType, Institution, StudyLevel, Subject
from app.schemas.setup import (
    DocumentTypeListData,
    DocumentTypeRead,
    InstitutionListData,
    InstitutionRead,
    InstitutionSuggestInput,
    StudyLevelListData,
    StudyLevelRead,
    SubjectListData,
    SubjectRead,
)
from app.services.storage import FileStorage


def slugify_institution(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")
    return (cleaned or "institution")[:64]


async def generate_unique_model_slug(
    db: AsyncSession,
    model,
    base_text: str,
    *,
    preferred_slug: str | None = None,
    exclude_id: int | None = None,
    conflict_message: str = "A record with this slug already exists",
) -> str:
    candidate = slugify_institution(preferred_slug or base_text)[:60]
    if preferred_slug:
        conflict = await db.scalar(
            select(model.id).where(
                model.slug == candidate,
                model.id != exclude_id if exclude_id is not None else True,
            )
        )
        if conflict is not None:
            raise HTTPException(409, conflict_message)
        return candidate

    suffix = 0
    while True:
        slug = candidate if suffix == 0 else f"{candidate[:54]}_{suffix}"
        conflict = await db.scalar(
            select(model.id).where(
                model.slug == slug,
                model.id != exclude_id if exclude_id is not None else True,
            )
        )
        if conflict is None:
            return slug
        suffix += 1


async def generate_unique_slug(
    db: AsyncSession,
    base_text: str,
    *,
    preferred_slug: str | None = None,
    exclude_id: int | None = None,
) -> str:
    return await generate_unique_model_slug(
        db,
        Institution,
        base_text,
        preferred_slug=preferred_slug,
        exclude_id=exclude_id,
        conflict_message="An institution with this slug already exists",
    )


def serialize_study_level(level: StudyLevel) -> StudyLevelRead:
    return StudyLevelRead(
        id=level.id,
        code=level.code,
        label=level.name,
        subtitle=level.subtitle,
        badge=level.badge,
        sort_order=level.sort_order,
        is_active=level.is_active,
    )


def serialize_document_type(doc_type: DocumentType) -> DocumentTypeRead:
    return DocumentTypeRead(
        id=doc_type.id,
        slug=doc_type.slug,
        name=doc_type.name,
        description=doc_type.description,
        sort_order=doc_type.sort_order,
        is_active=doc_type.is_active,
    )


async def list_document_types(db: AsyncSession) -> DocumentTypeListData:
    rows = (
        await db.scalars(
            select(DocumentType)
            .where(DocumentType.is_active.is_(True))
            .order_by(DocumentType.sort_order.asc(), DocumentType.name.asc(), DocumentType.id.asc())
        )
    ).all()
    items = [serialize_document_type(row) for row in rows]
    return DocumentTypeListData(total=len(items), items=items)


async def list_subjects(db: AsyncSession) -> SubjectListData:
    rows = (
        await db.scalars(
            select(Subject)
            .where(Subject.is_active.is_(True))
            .order_by(Subject.name.asc(), Subject.id.asc())
        )
    ).all()
    items = [SubjectRead(id=row.id, name=row.name, is_active=row.is_active) for row in rows]
    return SubjectListData(total=len(items), items=items)


def serialize_institution(
    inst: Institution, storage: FileStorage | None = None
) -> InstitutionRead:
    return InstitutionRead(
        id=inst.id,
        slug=inst.slug,
        study_level_id=inst.study_level_id,
        study_level=inst.study_level.code if inst.study_level else "",
        name=inst.name,
        short_name=inst.short_name,
        category=inst.category,
        location=inst.location,
        logo=inst.logo,
        logo_url=storage.url(inst.logo) if storage and inst.logo else None,
        is_popular=inst.is_popular,
        is_verified=inst.is_verified,
        is_active=inst.is_active,
    )


async def resolve_study_level(
    db: AsyncSession,
    *,
    study_level_code: str | None = None,
    study_level_id: int | None = None,
    require_active: bool = True,
) -> StudyLevel:
    level = None
    if study_level_id is not None:
        level = await db.get(StudyLevel, study_level_id)
        if level is not None and study_level_code and level.code != study_level_code.lower():
            raise HTTPException(422, "study_level and study_level_id do not match")
    elif study_level_code:
        level = await db.scalar(
            select(StudyLevel).where(StudyLevel.code == study_level_code.strip().lower())
        )
    if level is None:
        raise HTTPException(404, "Study level not found")
    if require_active and not level.is_active:
        raise HTTPException(422, "Selected study level is inactive")
    return level


async def resolve_institution(
    db: AsyncSession, identifier: str, *, public_only: bool = False
) -> Institution:
    cleaned = identifier.strip()
    if not cleaned:
        raise HTTPException(404, "Institution not found")
    if cleaned.isdigit():
        condition = Institution.id == int(cleaned)
    else:
        condition = Institution.slug == cleaned.lower()
    query = select(Institution).where(condition)
    if public_only:
        query = query.where(Institution.is_active.is_(True), Institution.is_verified.is_(True))
    inst = await db.scalar(query)
    if inst is None:
        raise HTTPException(404, "Institution not found")
    return inst


async def list_study_levels(
    db: AsyncSession, *, include_inactive: bool = False
) -> StudyLevelListData:
    query = select(StudyLevel)
    if not include_inactive:
        query = query.where(StudyLevel.is_active.is_(True))
    rows = (await db.scalars(query.order_by(StudyLevel.sort_order.asc(), StudyLevel.id.asc()))).all()
    items = [serialize_study_level(row) for row in rows]
    return StudyLevelListData(total=len(items), items=items)


async def list_institutions(
    db: AsyncSession,
    storage: FileStorage | None,
    *,
    study_level: str | None = None,
    search: str | None = None,
    popular_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> InstitutionListData:
    filters = [Institution.is_active.is_(True), Institution.is_verified.is_(True)]
    resolved_code: str | None = None
    if study_level:
        level = await resolve_study_level(db, study_level_code=study_level, require_active=True)
        filters.append(Institution.study_level_id == level.id)
        resolved_code = level.code
    if popular_only:
        filters.append(Institution.is_popular.is_(True))
    if search and search.strip():
        q = search.strip()
        filters.append(
            or_(
                Institution.name.icontains(q, autoescape=True),
                Institution.short_name.icontains(q, autoescape=True),
            )
        )

    total = await db.scalar(select(func.count()).select_from(Institution).where(*filters)) or 0
    rows = (
        await db.scalars(
            select(Institution)
            .where(*filters)
            .order_by(Institution.is_popular.desc(), Institution.name.asc(), Institution.id.asc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return InstitutionListData(
        study_level=resolved_code,
        total=total,
        items=[serialize_institution(row, storage) for row in rows],
    )


async def suggest_institution(
    db: AsyncSession,
    payload: InstitutionSuggestInput,
    storage: FileStorage | None = None,
    *,
    suggested_by_user_id: int | None = None,
) -> tuple[InstitutionRead, bool]:
    """Save a custom institution as pending (is_verified=False) for admin review.

    Returns (serialized_institution, created). If an active unverified suggestion with
    the same study level and name already exists, reuses it so signup is idempotent.
    """
    level = await resolve_study_level(
        db,
        study_level_code=payload.study_level,
        study_level_id=payload.study_level_id,
        require_active=True,
    )
    existing = await db.scalar(
        select(Institution).where(
            Institution.study_level_id == level.id,
            func.lower(Institution.name) == payload.name.lower(),
        )
    )
    if existing is not None:
        if not existing.is_active:
            raise HTTPException(409, "This institution is currently unavailable")
        if existing.is_verified:
            raise HTTPException(409, "This institution already exists in the verified list")
        return serialize_institution(existing, storage), False

    slug = await generate_unique_slug(db, payload.short_name or payload.name)
    inst = Institution(
        study_level_id=level.id,
        slug=slug,
        name=payload.name,
        short_name=payload.short_name,
        category=payload.category,
        location=payload.location,
        is_popular=False,
        is_verified=False,
        is_active=True,
        suggested_by_user_id=suggested_by_user_id,
    )
    db.add(inst)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            409, "An institution with this name already exists under the selected study level"
        ) from None
    await db.refresh(inst)
    response_cache.invalidate_prefix("academic:institutions", "resources:filters")
    return serialize_institution(inst, storage), True

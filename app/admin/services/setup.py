from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import or_, select

from app.admin.services.common import commit
from app.core.cache import response_cache
from app.models import DocumentType, Institution, ReferralCode, StudyLevel, Subject
from app.schemas.setup import (
    DocumentTypeInput,
    InstitutionFormInput,
    ReferralCodeInput,
    SetupInput,
    StudyLevelInput,
)
from app.services.institutions import generate_unique_model_slug, generate_unique_slug
from app.services.storage import delete_image, store_image

LOGO_MAX_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True)
class SetupResource:
    key: str
    path: str
    title: str
    singular: str
    model: type
    schema: type[BaseModel]


RESOURCES = (
    SetupResource(
        "study_levels", "study-levels", "Study Levels", "study level", StudyLevel, StudyLevelInput
    ),
    SetupResource(
        "institutions",
        "institutions",
        "Institutions",
        "institution",
        Institution,
        InstitutionFormInput,
    ),
    SetupResource("subjects", "subjects", "Subjects", "subject", Subject, SetupInput),
    SetupResource(
        "document_types",
        "document-types",
        "Document Types",
        "document type",
        DocumentType,
        DocumentTypeInput,
    ),
    SetupResource(
        "referral_codes",
        "referral-codes",
        "Referral Codes",
        "referral code",
        ReferralCode,
        ReferralCodeInput,
    ),
)


async def save_setup_record(db, resource, payload, record=None, *, logo=None, storage=None):
    old_logo = record.logo if record is not None and resource.model is Institution else None
    new_logo = None
    if logo is not None and resource.model is Institution:
        new_logo = await store_image(storage, logo, "logo", max_bytes=LOGO_MAX_BYTES, label="Logo")

    data = payload.model_dump()
    if resource.model is Institution:
        data["slug"] = await generate_unique_slug(
            db,
            data.get("short_name") or data["name"],
            preferred_slug=data.get("slug"),
            exclude_id=record.id if record is not None else None,
        )
    elif resource.model is DocumentType:
        data["slug"] = await generate_unique_model_slug(
            db,
            DocumentType,
            data["name"],
            preferred_slug=data.get("slug"),
            exclude_id=record.id if record is not None else None,
            conflict_message="A document type with this slug already exists",
        )

    if record is None:
        record = resource.model(**data)
        db.add(record)
    else:
        for key, value in data.items():
            setattr(record, key, value)
    if new_logo:
        record.logo = new_logo
    try:
        await commit(db, f"A {resource.singular} with these details already exists.")
    except BaseException:
        if new_logo:
            await delete_image(storage, new_logo, "logo")
        raise
    if new_logo:
        await delete_image(storage, old_logo, "logo")
    response_cache.invalidate_prefix("academic:", "resources:filters", "resources:catalog", "stores:popular")
    return record


async def delete_setup_record(db, resource, record, *, storage=None):
    old_logo = record.logo if resource.model is Institution else None
    await db.delete(record)
    await commit(db, f"This {resource.singular} is used by a profile. Deactivate it instead.")
    if old_logo:
        await delete_image(storage, old_logo, "logo")
    response_cache.invalidate_prefix("academic:", "resources:filters", "resources:catalog", "stores:popular")


def option_label(record):
    if isinstance(record, ReferralCode):
        return record.code
    short_name = getattr(record, "short_name", None)
    return f"{record.name} ({short_name})" if short_name else record.name


async def search_options(db, resource, query, page):
    model = resource.model
    filters = [model.is_active.is_(True)]
    if model is Institution:
        filters.append(Institution.is_verified.is_(True))
    if query:
        if model is ReferralCode:
            terms = [ReferralCode.code.icontains(query, autoescape=True)]
        else:
            terms = [model.name.icontains(query, autoescape=True)]
            if model is Institution:
                terms.append(model.short_name.icontains(query, autoescape=True))
            elif model is StudyLevel:
                terms.append(model.code.icontains(query, autoescape=True))
            elif model is DocumentType:
                terms.append(model.slug.icontains(query, autoescape=True))
        filters.append(or_(*terms))

    order = (
        (Institution.is_popular.desc(), Institution.name.asc(), Institution.id.asc())
        if model is Institution
        else (StudyLevel.sort_order.asc(), StudyLevel.name.asc(), StudyLevel.id.asc())
        if model is StudyLevel
        else (DocumentType.sort_order.asc(), DocumentType.name.asc(), DocumentType.id.asc())
        if model is DocumentType
        else (ReferralCode.code.asc(), ReferralCode.id.asc())
        if model is ReferralCode
        else (model.name.asc(), model.id.asc())
    )
    rows = (
        await db.scalars(
            select(model).where(*filters).order_by(*order).offset((page - 1) * 20).limit(21)
        )
    ).all()
    return {
        "results": [{"id": row.id, "text": option_label(row)} for row in rows[:20]],
        "pagination": {"more": len(rows) > 20},
    }


async def profile_choice_context(db, values):
    choices = []
    for resource, field, label in [
        (RESOURCES[0], "study_level_id", "Study level"),
        (RESOURCES[1], "institution_id", "Institution"),
    ]:
        try:
            selected_id = int(values.get(field) or 0)
        except (ValueError, TypeError):
            selected_id = 0
        record = await db.get(resource.model, selected_id) if selected_id > 0 else None
        choices.append(
            {
                "field": field,
                "label": label,
                "resource": resource.key,
                "selected_label": option_label(record) if record else "",
                "inactive": record is not None and not record.is_active,
                "unverified": record is not None and getattr(record, "is_verified", True) is False,
            }
        )
    return {"choices": choices}

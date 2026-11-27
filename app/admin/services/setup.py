from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import or_, select

from app.admin.services.common import commit
from app.models import StudyLevel, Subject, University
from app.schemas.setup import SetupInput, UniversityInput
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
        "study_levels", "study-levels", "Study Levels", "study level", StudyLevel, SetupInput
    ),
    SetupResource(
        "universities", "universities", "Universities", "university", University, UniversityInput
    ),
    SetupResource("subjects", "subjects", "Subjects", "subject", Subject, SetupInput),
)


async def save_setup_record(db, resource, payload, record=None, *, logo=None, storage=None):
    old_logo = record.logo if record is not None and resource.model is University else None
    new_logo = None
    if logo is not None and resource.model is University:
        new_logo = await store_image(storage, logo, "logo", max_bytes=LOGO_MAX_BYTES, label="Logo")
    if record is None:
        record = resource.model(**payload.model_dump())
        db.add(record)
    else:
        for key, value in payload.model_dump().items():
            setattr(record, key, value)
    if new_logo:
        record.logo = new_logo
    try:
        await commit(db, f"A {resource.singular} with this name already exists.")
    except BaseException:
        if new_logo:
            await delete_image(storage, new_logo, "logo")
        raise
    if new_logo:
        await delete_image(storage, old_logo, "logo")
    return record


async def delete_setup_record(db, resource, record, *, storage=None):
    old_logo = record.logo if resource.model is University else None
    await db.delete(record)
    await commit(db, f"This {resource.singular} is used by a profile. Deactivate it instead.")
    if old_logo:
        await delete_image(storage, old_logo, "logo")


def option_label(record):
    acronym = getattr(record, "acronym", None)
    return f"{record.name} ({acronym})" if acronym else record.name


async def search_options(db, resource, query, page):
    model = resource.model
    filters = [model.is_active.is_(True)]
    if query:
        terms = [model.name.icontains(query, autoescape=True)]
        if model is University:
            terms.append(model.acronym.icontains(query, autoescape=True))
        filters.append(or_(*terms))
    rows = (
        await db.scalars(
            select(model)
            .where(*filters)
            .order_by(model.name, model.id)
            .offset((page - 1) * 20)
            .limit(21)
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
        (RESOURCES[1], "university_id", "University"),
        (RESOURCES[2], "subject_id", "Subject"),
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
            }
        )
    return {"choices": choices}

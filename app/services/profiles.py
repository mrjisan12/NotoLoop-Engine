from fastapi import HTTPException
from sqlalchemy import select

from app.models import Institution, StudyLevel, Subject


async def validated_profile_values(db, payload, current=None):
    """Validate choices on both admin forms and public student signup."""
    values = payload.model_dump(exclude_unset=True)
    level_code = values.pop("study_level", None)
    inst_slug = values.pop("institution_slug", None)

    if level_code is not None:
        level = await db.scalar(select(StudyLevel).where(StudyLevel.code == level_code))
        if level is None or (
            payload.study_level_id is not None and payload.study_level_id != level.id
        ):
            raise HTTPException(422, "Choose a valid study level")
        values["study_level_id"] = level.id

    if inst_slug is not None:
        inst = await db.scalar(select(Institution).where(Institution.slug == inst_slug))
        if inst is None or (
            payload.institution_id is not None and payload.institution_id != inst.id
        ):
            raise HTTPException(422, "Choose a valid institution")
        values["institution_id"] = inst.id

    selected_institution = None
    for field, model, label in [
        ("study_level_id", StudyLevel, "study level"),
        ("institution_id", Institution, "institution"),
        ("subject_id", Subject, "subject"),
    ]:
        selected_id = values.get(field)
        if selected_id is None:
            continue
        record = await db.get(model, selected_id)
        unchanged = current is not None and getattr(current, field) == selected_id
        if record is None or (not record.is_active and not unchanged):
            raise HTTPException(422, f"Choose an active {label} from the available options")
        if model is Institution:
            selected_institution = record

    if selected_institution is not None:
        effective_level_id = values.get(
            "study_level_id",
            current.study_level_id if current is not None and "study_level_id" not in values else None,
        )
        if effective_level_id is None:
            values["study_level_id"] = selected_institution.study_level_id
        elif selected_institution.study_level_id != effective_level_id:
            raise HTTPException(
                422, "Selected institution does not belong to the chosen study level"
            )

    return values

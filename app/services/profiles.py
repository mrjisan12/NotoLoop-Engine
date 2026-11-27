from fastapi import HTTPException
from sqlalchemy import select

from app.models import StudyLevel, Subject, University

LEGACY_STUDY_LEVEL_NAMES = {
    "undergraduate": "Undergraduate",
    "postgraduate": "Postgraduate",
    "high_school": "High School",
    "other": "Other",
}


async def validated_profile_values(db, payload, current=None):
    """Validate choices on both admin forms and public student signup."""
    values = payload.model_dump()
    legacy_level = values.pop("study_level")
    if legacy_level is not None:
        level = await db.scalar(
            select(StudyLevel).where(StudyLevel.name == LEGACY_STUDY_LEVEL_NAMES[legacy_level])
        )
        if level is None or (
            payload.study_level_id is not None and payload.study_level_id != level.id
        ):
            raise HTTPException(422, "Choose a valid study level")
        values["study_level_id"] = level.id
    for field, model, label in [
        ("study_level_id", StudyLevel, "study level"),
        ("university_id", University, "university"),
        ("subject_id", Subject, "subject"),
    ]:
        selected_id = values[field]
        if selected_id is None:
            continue
        record = await db.get(model, selected_id)
        unchanged = current is not None and getattr(current, field) == selected_id
        if record is None or (not record.is_active and not unchanged):
            raise HTTPException(422, f"Choose an active {label} from the available options")
    return values

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

PAGE_SIZE = 20


async def find_or_404(db, model, object_id):
    obj = await db.get(model, object_id)
    if obj is None:
        raise HTTPException(404, "The requested record was not found")
    return obj


async def selected_records(db, model, ids):
    ids = set(ids)
    objects = list((await db.scalars(select(model).where(model.id.in_(ids)))).all())
    if len(objects) != len(ids):
        raise HTTPException(400, "One or more selected records no longer exist")
    return objects


async def commit(db, message="A record with these details already exists"):
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, message) from None


async def list_page(
    db, model, search_columns, query, page, *, statement=None, extra_filters=()
):
    """Apply consistent search and pagination, retaining any eager-loading options."""
    filters = list(extra_filters)
    cleaned_q = (query or "").strip()
    if cleaned_q:
        search_clauses = [column.ilike(f"%{cleaned_q}%") for column in search_columns]
        numeric_q = cleaned_q.lstrip("#")
        if numeric_q.isdigit():
            search_clauses.append(model.id == int(numeric_q))
        filters.append(or_(*search_clauses))
    count = int((await db.scalar(select(func.count()).select_from(model).where(*filters))) or 0)
    if statement is None:
        statement = select(model)
    records = (
        await db.scalars(
            statement.where(*filters)
            .order_by(model.id.desc())
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        )
    ).all()
    return records, max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE), count

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.admin.dependencies import AdminDB
from app.admin.services.common import PAGE_SIZE, commit, find_or_404
from app.admin.templating import redirect, render
from app.core.cache import response_cache
from app.models import StoreResource, StoreReview
from app.permissions.dependencies import require_permission

router = APIRouter(prefix="/reviews", dependencies=[Depends(require_permission("reviews:read"))])


@router.get("", name="admin_reviews")
async def reviews_list(
    request: Request,
    db: AdminDB,
    q: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    filters = []
    cleaned_q = q.strip()
    if cleaned_q:
        pattern = f"%{cleaned_q}%"
        search_clauses = [
            StoreReview.reviewer_name.ilike(pattern),
            StoreReview.reviewer_institution.ilike(pattern),
            StoreReview.comment.ilike(pattern),
            StoreReview.resource_title.ilike(pattern),
        ]
        numeric_q = cleaned_q.lstrip("#")
        if numeric_q.isdigit():
            search_clauses.append(StoreReview.id == int(numeric_q))
        filters.append(or_(*search_clauses))

    count = int((await db.scalar(select(func.count(StoreReview.id)).where(*filters))) or 0)
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)

    stmt = (
        select(StoreReview)
        .options(selectinload(StoreReview.resource))
        .where(*filters)
        .order_by(StoreReview.created_at.desc(), StoreReview.id.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    )
    rows = list((await db.scalars(stmt)).all())
    return render(
        request,
        "reviews.html",
        title="Reviews",
        active_page="reviews",
        reviews=rows,
        count=count,
        page=page,
        pages=pages,
        q=cleaned_q,
    )


@router.post(
    "/{review_id}/toggle",
    name="admin_reviews_toggle",
    dependencies=[Depends(require_permission("reviews:update"))],
)
async def toggle_review(request: Request, review_id: int, db: AdminDB):
    review = await find_or_404(db, StoreReview, review_id)
    review.is_active = not review.is_active
    await db.flush()

    if review.resource_id is not None:
        resource = await db.get(StoreResource, review.resource_id)
        if resource is not None:
            agg = (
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
            resource.reviews_count = int(agg[0] or 0)
            resource.rating_avg = round(float(agg[1] or 0.0), 1)

    await commit(db)
    response_cache.invalidate_prefix("resources:", "stores:popular")
    state = "restored" if review.is_active else "hidden"
    return redirect(request, "admin_reviews", f"Review #{review.id} {state}.")

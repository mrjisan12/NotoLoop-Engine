from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.models import (
    Permission,
    ResourcePurchase,
    Role,
    Suggestion,
    User,
    UserStatus,
    user_roles,
)
from app.permissions.policies import can_admin
from app.repositories.users import user_query


async def dashboard_data(db, actor):
    cards = []
    recent_users = []
    analytics_allowed = can_admin(actor, "analytics:read")
    if analytics_allowed:
        total = await db.scalar(select(func.count()).select_from(User))
        active = await db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.is_active.is_(True), User.status == UserStatus.ACTIVE)
        )
        total_sales_row = (
            await db.execute(
                select(
                    func.coalesce(func.sum(ResourcePurchase.amount_paid), 0),
                    func.count(ResourcePurchase.id),
                ).where(ResourcePurchase.status == "completed")
            )
        ).one()
        total_sales_bdt = int(total_sales_row[0] or 0)
        total_sales_count = int(total_sales_row[1] or 0)

        suggestion_row = (
            await db.execute(
                select(
                    func.coalesce(func.avg(Suggestion.rating), 0.0),
                    func.count(Suggestion.id),
                )
            )
        ).one()
        avg_suggestion_rating = round(float(suggestion_row[0] or 0.0), 1)
        suggestion_count = int(suggestion_row[1] or 0)

        cards.extend(
            [
                {
                    "label": "Total users",
                    "value": total,
                    "detail": "Accounts in your workspace",
                    "icon": "users",
                },
                {
                    "label": "Active users",
                    "value": active,
                    "detail": "Ready to access NotoLoop",
                    "icon": "activity",
                },
                {
                    "label": "Total Sales",
                    "value": f"BDT {total_sales_bdt:,}",
                    "detail": f"From {total_sales_count} completed note sales",
                    "icon": "activity",
                },
                {
                    "label": "Avg Suggestion Rating",
                    "value": f"{avg_suggestion_rating:.1f} / 5 ★",
                    "detail": f"From {suggestion_count} suggestion box ratings",
                    "icon": "shield",
                },
            ]
        )
    if can_admin(actor, "users:read"):
        recent_users = (await db.scalars(user_query().order_by(User.id.desc()).limit(5))).all()
    for model, label, icon in [
        (Role, "Roles", "shield"),
        (Permission, "Permissions", "key"),
    ]:
        if analytics_allowed:
            cards.append(
                {
                    "label": label,
                    "value": await db.scalar(select(func.count()).select_from(model)),
                    "detail": "Access configured for your team",
                    "icon": icon,
                }
            )
    return {"cards": cards, "recent_users": recent_users}


async def analytics_data(db):
    roles = (
        await db.execute(
            select(Role.display_name, func.count(user_roles.c.user_id))
            .outerjoin(user_roles, user_roles.c.role_id == Role.id)
            .group_by(Role.id, Role.display_name)
            .order_by(Role.display_name)
        )
    ).all()
    statuses = (await db.execute(select(User.status, func.count()).group_by(User.status))).all()
    today = datetime.now(UTC).date()
    start = datetime.combine(today - timedelta(days=6), datetime.min.time(), tzinfo=UTC)
    signups = (
        await db.execute(
            select(func.date(User.created_at), func.count())
            .where(User.created_at >= start)
            .group_by(func.date(User.created_at))
        )
    ).all()
    by_date = {str(day): count for day, count in signups}
    days = [
        {
            "label": (today - timedelta(days=6 - index)).strftime("%a"),
            "count": by_date.get(str(today - timedelta(days=6 - index)), 0),
        }
        for index in range(7)
    ]
    return {
        "role_counts": roles,
        "role_max": max([count for _, count in roles] or [1]) or 1,
        "statuses": [(status.value, count) for status, count in statuses],
        "days": days,
        "day_max": max([day["count"] for day in days] or [1]) or 1,
    }

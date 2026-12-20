"""Discover permission guards on registered routes and insert missing records."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.routing import APIRoute
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Permission

RESOURCE_MODULES = {
    "users": "User Management",
    "roles": "Role Management",
    "permissions": "Permission Management",
    "profiles": "Student Profiles",
    "institutions": "Institutions",
    "study_levels": "Study Levels",
    "subjects": "Subjects",
    "document_types": "Document Types",
    "referral_codes": "Referral Codes",
    "promo_popups": "Promo Popups",
    "suggestions": "Suggestions Box",
    "transactions": "Transaction Summary",
    "chatbot_faqs": "Chatbot Knowledge Base",
    "contact_requests": "Contact Requests",
}


@dataclass(frozen=True)
class PermissionDefinition:
    name: str
    display_name: str
    module: str


def permission_definition(name: str) -> PermissionDefinition:
    if len(name) > 100 or not re.fullmatch(r"[a-z][a-z0-9_]*:[a-z][a-z0-9_]*", name):
        raise ValueError(f"Invalid permission key: {name!r}. Use resource:action.")
    resource, action = name.split(":")
    label = resource.replace("_", " ").title()
    module = RESOURCE_MODULES.get(resource, label[:50])
    return PermissionDefinition(name, f"{action.replace('_', ' ').title()} {label}", module)


def discover_permissions(app: FastAPI) -> dict[str, PermissionDefinition]:
    """Inspect guards without executing them. No directory scan or manual registry."""
    discovered = {}
    seen = set()

    def dependencies(items):
        for dependency in items:
            call = getattr(dependency, "call", None) or getattr(dependency, "dependency", None)
            name = getattr(call, "required_permission", None)
            if isinstance(name, str):
                discovered[name] = permission_definition(name)
            dependencies(getattr(dependency, "dependencies", ()))

    def routes(items):
        for route in items:
            if id(route) in seen:
                continue
            seen.add(id(route))
            if isinstance(route, APIRoute):
                dependencies(route.dependant.dependencies)
            # FastAPI 0.152 keeps included routers rather than flattening them.
            included = getattr(route, "original_router", None)
            context = getattr(route, "include_context", None)
            dependencies(getattr(context, "dependencies", ()) or ())
            routes(getattr(included, "routes", ()) or getattr(route, "routes", ()))

    routes(app.routes)
    return dict(sorted(discovered.items()))


async def sync_permissions(
    db: AsyncSession, definitions: Iterable[PermissionDefinition]
) -> list[str]:
    """Add missing keys only. Preserve custom labels, obsolete keys, and all grants.

    The caller commits. ON CONFLICT makes simultaneous refresh requests safe.
    """
    catalog = {definition.name: definition for definition in definitions}
    if not catalog:
        return []
    dialect = db.get_bind().dialect.name
    if dialect not in {"postgresql", "sqlite"}:
        raise ValueError("Permission synchronization supports PostgreSQL and SQLite")
    insert = postgres_insert if dialect == "postgresql" else sqlite_insert
    values = [
        {"name": item.name, "display_name": item.display_name, "module": item.module}
        for item in catalog.values()
    ]
    statement = (
        insert(Permission)
        .values(values)
        .on_conflict_do_nothing(index_elements=[Permission.name])
        .returning(Permission.name)
    )
    return sorted((await db.scalars(statement)).all())

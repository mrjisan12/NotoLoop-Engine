from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, FastAPI

from app.permissions.catalog import discover_permissions, permission_definition
from app.permissions.dependencies import require_permission


def test_discovery_includes_nested_and_router_level_guards():
    app = FastAPI()
    inner = APIRouter(dependencies=[Depends(require_permission("reports:read"))])

    async def nested_guard(
        actor: Annotated[object, Depends(require_permission("reports:update"))],
    ):
        return actor

    @inner.get("/reports", dependencies=[Depends(nested_guard)])
    async def reports():
        return {}

    outer = APIRouter()
    outer.include_router(inner, dependencies=[Depends(require_permission("reports:export"))])
    app.include_router(outer)
    require_permission("unregistered:read")
    assert set(discover_permissions(app)) == {"reports:read", "reports:update", "reports:export"}


@pytest.mark.parametrize("name", ["invalid", "users:*", "Users:read", "a:" + "x" * 100])
def test_invalid_permission_is_rejected_at_declaration(name):
    with pytest.raises(ValueError, match="Invalid permission key"):
        require_permission(name)


def test_generated_permission_labels():
    definition = permission_definition("course_notes:publish")
    assert definition.display_name == "Publish Course Notes"
    assert definition.module == "Course Notes"

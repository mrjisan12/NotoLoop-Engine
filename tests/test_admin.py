import re
from types import SimpleNamespace

import httpx
import pytest
from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models import Permission, Role, User, UserStatus
from app.permissions.dependencies import require_permission
from app.repositories.users import get_user


async def csrf(context, path="/admin/"):
    response = await context.client.get(path)
    assert response.status_code == 200, response.text
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text).group(1)


async def login(context, username="admin", password="Local-test-admin-123"):
    token = await csrf(context, "/admin/login")
    return await context.client.post(
        "/admin/login", data={"username": username, "password": password, "csrf_token": token}
    )


async def post(context, path, data=None):
    token = await csrf(context)
    return await context.client.post(path, data={"csrf_token": token, **(data or {})})


async def role_id(context, name):
    async with context.factory() as db:
        return await db.scalar(select(Role.id).where(Role.name == name))


async def moderator(context):
    async with context.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        user = User(
            full_name="Moderator",
            username="moderator",
            email="moderator@example.com",
            password=await hash_password("Moderator-password-123"),
            roles=[role],
        )
        db.add(user)
        await db.commit()
        return user.id


async def student(context, username="student_one"):
    headers = {"X-API-Token": settings.API_TOKEN.get_secret_value()}
    email = f"{username}@example.com"
    response = await context.client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Test Student",
            "username": username,
            "email": email,
            "password": "Student-password-123",
            "confirm_password": "Student-password-123",
            "referral_code": "NOTOFREE",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    otp = context.email_sender.latest_otp(email)
    verify = await context.client.post(
        "/api/v1/auth/verify-otp",
        json={"email": email, "otp": otp},
        headers=headers,
    )
    assert verify.status_code == 200, verify.text
    return verify.json()["data"]["user"]


def account_data(role_ids, **overrides):
    return {
        "full_name": "New User",
        "username": "new_user",
        "email": "new@example.com",
        "password": "New-account-password-123",
        "status": "active",
        "is_active": "1",
        "role_ids": [str(pk) for pk in role_ids],
        **overrides,
    }


async def test_public_login_and_protected_pages(auth_app):
    page = await auth_app.client.get("/admin/login")
    assert page.status_code == 200
    assert "Sign in to your workspace" in page.text
    assert 'name="csrf_token"' in page.text
    for path in (
        "/admin/",
        "/admin/users",
        "/admin/roles",
        "/admin/permissions",
        "/admin/analytics",
    ):
        protected = await auth_app.client.get(path)
        assert protected.status_code == 303
        assert protected.headers["location"].endswith("/admin/login")
    assert (await auth_app.client.get("/static/css/admin.css")).status_code == 200
    assert (await auth_app.client.get("/static/js/admin.js")).status_code == 200


async def test_login_session_dashboard_and_logout(auth_app):
    result = await login(auth_app)
    assert result.status_code == 303
    cookie = result.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/admin" in cookie
    dashboard = await auth_app.client.get("/admin/")
    assert dashboard.status_code == 200
    assert "Recent users" in dashboard.text
    assert dashboard.headers["cache-control"] == "no-store"
    assert dashboard.headers["x-frame-options"] == "DENY"
    assert (await auth_app.client.get("/admin/logout")).status_code == 405
    assert (await post(auth_app, "/admin/logout")).status_code == 303
    assert (await auth_app.client.get("/admin/users")).status_code == 303


@pytest.mark.parametrize("kind", ["missing", "incorrect", "cross-site"])
async def test_login_requires_valid_csrf_and_origin(auth_app, kind):
    token = await csrf(auth_app, "/admin/login")
    data = {"username": "admin", "password": "Local-test-admin-123"}
    if kind != "missing":
        data["csrf_token"] = token if kind == "cross-site" else "wrong-token"
    headers = {"Origin": "https://attacker.example"} if kind == "cross-site" else {}
    result = await auth_app.client.post("/admin/login", data=data, headers=headers)
    assert result.status_code == 403
    assert result.headers["content-type"].startswith("text/html")


async def test_authenticated_mutations_require_csrf(auth_app):
    await login(auth_app)
    result = await auth_app.client.post(
        "/admin/roles/create", data={"name": "injected", "display_name": "Injected"}
    )
    assert result.status_code == 403
    async with auth_app.factory() as db:
        assert await db.scalar(select(Role.id).where(Role.name == "injected")) is None


@pytest.mark.parametrize("change", ["suspend", "remove-role", "password", "inactive"])
async def test_account_changes_revoke_existing_admin_sessions(auth_app, change):
    await login(auth_app)
    async with auth_app.factory() as db:
        user = await get_user(db, auth_app.admin_id)
        if change == "suspend":
            user.status = UserStatus.SUSPENDED
        elif change == "remove-role":
            user.roles = []
        elif change == "inactive":
            user.is_active = False
        else:
            user.password = await hash_password("Changed-admin-password-123")
        await db.commit()
    assert (await auth_app.client.get("/admin/users")).status_code == 303


async def test_create_user_hashes_password_and_assigns_roles(auth_app):
    await login(auth_app)
    ids = [await role_id(auth_app, "moderator"), await role_id(auth_app, "student")]
    result = await post(auth_app, "/admin/users/create", account_data(ids))
    assert result.status_code == 303, result.text
    async with auth_app.factory() as db:
        user = await db.scalar(select(User).where(User.username == "new_user"))
        assert await verify_password("New-account-password-123", user.password)
        assert sorted(role.name for role in user.roles) == ["moderator", "student"]
        user_id = user.id
    for path in ("/admin/users", f"/admin/users/{user_id}/edit"):
        page = await auth_app.client.get(path)
        assert page.status_code == 200, page.text
        assert "$2b$" not in page.text
        assert "New-account-password-123" not in page.text


async def test_invalid_user_form_keeps_password_private(auth_app):
    await login(auth_app)
    data = account_data([await role_id(auth_app, "student")], full_name="")
    result = await post(auth_app, "/admin/users/create", data)
    assert result.status_code == 422
    assert data["password"] not in result.text
    assert "Please check the following" in result.text
    async with auth_app.factory() as db:
        assert await db.scalar(select(func.count()).select_from(User)) == 1


async def test_user_duplicate_invalid_roles_and_blank_edit_password(auth_app):
    await login(auth_app)
    data = account_data([await role_id(auth_app, "student")])
    assert (await post(auth_app, "/admin/users/create", data)).status_code == 303
    duplicate = await post(auth_app, "/admin/users/create", data)
    assert duplicate.status_code == 409, duplicate.text
    invalid = await post(
        auth_app,
        "/admin/users/create",
        account_data([999999], username="invalid_role", email="invalid@example.com"),
    )
    assert invalid.status_code == 400
    async with auth_app.factory() as db:
        user = await db.scalar(select(User).where(User.username == "new_user"))
        user_id, original_hash = user.id, user.password
    edited = await post(
        auth_app,
        f"/admin/users/{user_id}/edit",
        {**data, "password": "", "full_name": "Updated User"},
    )
    assert edited.status_code == 303, edited.text
    async with auth_app.factory() as db:
        user = await get_user(db, user_id)
        assert user.full_name == "Updated User" and user.password == original_hash


async def test_permission_and_role_crud_and_assignment(auth_app):
    await login(auth_app)
    permission = {"name": "articles:read", "display_name": "Read articles", "module": "Articles"}
    assert (await post(auth_app, "/admin/permissions/create", permission)).status_code == 303
    assert (await post(auth_app, "/admin/permissions/create", permission)).status_code == 409
    async with auth_app.factory() as db:
        permission_id = await db.scalar(
            select(Permission.id).where(Permission.name == "articles:read")
        )
    role = {
        "display_name": "Content Reviewer",
        "description": "Reviews notes",
        "is_active": "1",
        "permission_ids": [str(permission_id)],
    }
    created = await post(auth_app, "/admin/roles/create", role)
    assert created.status_code == 303, created.text
    async with auth_app.factory() as db:
        record = await db.scalar(select(Role).where(Role.name == "content_reviewer"))
        assert [grant.name for grant in record.permissions] == ["articles:read"]
        created_role_id = record.id
    assert (await auth_app.client.get(f"/admin/roles/{created_role_id}/edit")).status_code == 200
    edited = await post(
        auth_app,
        f"/admin/permissions/{permission_id}/edit",
        {**permission, "display_name": "Browse notes"},
    )
    assert edited.status_code == 303
    role["permission_ids"] = []
    assert (await post(auth_app, f"/admin/roles/{created_role_id}/edit", role)).status_code == 303
    async with auth_app.factory() as db:
        assert (await db.get(Role, created_role_id)).permissions == []
    assert (await post(auth_app, f"/admin/roles/{created_role_id}/delete")).status_code == 303
    assert (await post(auth_app, f"/admin/permissions/{permission_id}/delete")).status_code == 303


async def test_deleting_permission_removes_role_grants(auth_app):
    await login(auth_app)
    async with auth_app.factory() as db:
        permission = Permission(name="reports:export", display_name="Export reports", module="Reports")
        role = Role(name="custom_editor", display_name="Custom Editor", permissions=[permission])
        db.add(role)
        await db.commit()
        permission_id, created_role_id = permission.id, role.id
    assert (await post(auth_app, f"/admin/permissions/{permission_id}/delete")).status_code == 303
    async with auth_app.factory() as db:
        assert (await db.get(Role, created_role_id)).permissions == []


async def test_builtin_roles_and_own_super_admin_access_are_protected(auth_app):
    await login(auth_app)
    super_role = await role_id(auth_app, "super_admin")
    assert (await post(auth_app, f"/admin/roles/{super_role}/delete")).status_code == 400
    assert (
        await post(
            auth_app,
            f"/admin/roles/{super_role}/edit",
            {"name": "renamed_admin", "display_name": "Admin", "is_active": "1"},
        )
    ).status_code == 422
    assert (await post(auth_app, f"/admin/users/{auth_app.admin_id}/delete")).status_code == 403
    data = account_data(
        [super_role],
        full_name="Admin",
        username="admin",
        email="admin@example.com",
        password="",
        status="suspended",
    )
    assert (await post(auth_app, f"/admin/users/{auth_app.admin_id}/edit", data)).status_code == 400


async def test_moderator_read_access_does_not_grant_direct_write_access(auth_app):
    await moderator(auth_app)
    assert (await login(auth_app, "moderator", "Moderator-password-123")).status_code == 303
    page = await auth_app.client.get("/admin/users")
    assert page.status_code == 200
    assert 'href="http://testserver/admin/users/create"' not in page.text
    for path in ("/admin/users/create", "/admin/roles/create", "/admin/permissions/create"):
        assert (await auth_app.client.get(path)).status_code == 403
    for path in (
        "/admin/roles/create",
        "/admin/permissions/create",
        f"/admin/users/{auth_app.admin_id}/delete",
    ):
        assert (await post(auth_app, path)).status_code == 403


async def test_permission_changes_apply_without_relogin(auth_app):
    await moderator(auth_app)
    await login(auth_app, "moderator", "Moderator-password-123")
    assert (await auth_app.client.get("/admin/users")).status_code == 200
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        role.permissions = [grant for grant in role.permissions if grant.name != "users:read"]
        await db.commit()
    assert (await auth_app.client.get("/admin/users")).status_code == 403
    assert (await auth_app.client.get("/admin/analytics")).status_code == 403
    dashboard = await auth_app.client.get("/admin/")
    assert dashboard.status_code == 200
    assert "Total users" not in dashboard.text


async def test_seeding_does_not_restore_revoked_permissions(auth_app):
    from scripts.seed_initial_data import seed_initial_data

    await moderator(auth_app)
    await login(auth_app, "moderator", "Moderator-password-123")
    assert (await auth_app.client.get("/admin/users")).status_code == 200
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        role.permissions = []
        await db.commit()
        await seed_initial_data(db)
    assert (await auth_app.client.get("/admin/users")).status_code == 403


async def test_users_permission_does_not_grant_analytics_access(auth_app):
    await moderator(auth_app)
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        role.permissions = [grant for grant in role.permissions if grant.name != "analytics:read"]
        await db.commit()
    await login(auth_app, "moderator", "Moderator-password-123")
    assert (await auth_app.client.get("/admin/users")).status_code == 200
    assert (await auth_app.client.get("/admin/analytics")).status_code == 403


async def test_moderator_cannot_escalate_roles_or_modify_staff(auth_app):
    record = await student(auth_app)
    await moderator(auth_app)
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        role.permissions.append(
            await db.scalar(select(Permission).where(Permission.name == "users:update"))
        )
        await db.commit()
    await login(auth_app, "moderator", "Moderator-password-123")
    assert (await auth_app.client.get(f"/admin/users/{auth_app.admin_id}/edit")).status_code == 403
    data = account_data(
        [await role_id(auth_app, "super_admin")],
        full_name=record["full_name"],
        username=record["username"],
        email=record["email"],
        password="",
    )
    denied = await post(auth_app, f"/admin/users/{record['id']}/edit", data)
    assert denied.status_code == 403
    data["role_ids"] = [str(await role_id(auth_app, "student"))]
    allowed = await post(auth_app, f"/admin/users/{record['id']}/edit", data)
    assert allowed.status_code == 303, allowed.text
    async with auth_app.factory() as db:
        user = await get_user(db, record["id"])
        assert [role.name for role in user.roles] == ["student"]


async def test_profile_edit_cannot_reassign_ownership(auth_app):
    record = await student(auth_app)
    await moderator(auth_app)
    await login(auth_app, "moderator", "Moderator-password-123")
    page = await auth_app.client.get(f"/admin/users/{record['id']}/profile")
    assert page.status_code == 200
    assert 'name="user_id"' not in page.text
    result = await post(
        auth_app,
        f"/admin/users/{record['id']}/profile",
        {"study_level": "university", "academic_year": "2027"},
    )
    assert result.status_code == 303, result.text
    forged = await post(
        auth_app, f"/admin/users/{record['id']}/profile", {"user_id": str(auth_app.admin_id)}
    )
    assert forged.status_code == 422
    async with auth_app.factory() as db:
        user = await get_user(db, record["id"])
        assert user.profile.user_id == record["id"]
        assert user.profile.study_level == "university"


async def test_search_pagination_and_html_escaping(auth_app):
    await login(auth_app)
    data = account_data([await role_id(auth_app, "student")], full_name="<script>alert(1)</script>")
    assert (await post(auth_app, "/admin/users/create", data)).status_code == 303
    page = await auth_app.client.get("/admin/users?q=new_user")
    assert page.status_code == 200
    assert "&lt;script&gt;" in page.text and "<script>alert(1)</script>" not in page.text
    async with auth_app.factory() as db:
        admin = await db.get(User, auth_app.admin_id)
        db.add_all(
            [
                User(
                    full_name=f"Page User {index}",
                    username=f"page_{index}",
                    email=f"page_{index}@example.com",
                    password=admin.password,
                    roles=[],
                )
                for index in range(21)
            ]
        )
        await db.commit()
    first = await auth_app.client.get("/admin/users?q=page_")
    second = await auth_app.client.get("/admin/users?q=page_&page=2")
    assert first.status_code == second.status_code == 200
    assert "Page 1 of 2" in first.text and "Page 2 of 2" in second.text


async def test_dashboard_analytics_and_notes_scaffold(auth_app):
    await login(auth_app)
    assert (await auth_app.client.get("/admin/analytics")).status_code == 200
    notes = await auth_app.client.get("/admin/notes")
    assert notes.status_code == 200 and "All notes" in notes.text
    assert (await auth_app.client.get("/admin/permissions?page=0")).status_code == 422


@pytest.mark.parametrize("resource", ["users", "roles", "permissions", "analytics", "notes"])
async def test_admin_role_form_revokes_existing_moderator_session(auth_app, resource):
    from scripts.seed_initial_data import seed_initial_data

    await moderator(auth_app)
    await login(auth_app)
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        grant = await db.scalar(select(Permission).where(Permission.name == f"{resource}:read"))
        role_pk = role.id
        grant_ids = {item.id for item in role.permissions} | {grant.id}
        target_id = grant.id
    data = {"display_name": "Moderator", "is_active": "1"}
    edit_path = f"/admin/roles/{role_pk}/edit"

    async def assign(ids):
        result = await post(auth_app, edit_path, {**data, "permission_ids": list(map(str, ids))})
        assert result.status_code == 303, result.text

    await assign(grant_ids)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app.app), base_url="http://testserver"
    ) as client:
        session = SimpleNamespace(client=client)
        await login(session, "moderator", "Moderator-password-123")
        path = f"/admin/{resource}"
        assert (await client.get(path)).status_code == 200
        await assign(grant_ids - {target_id})
        assert (await client.get(path)).status_code == 403
        assert (await post(auth_app, "/admin/permissions/refresh")).status_code == 303
        async with auth_app.factory() as db:
            await seed_initial_data(db)
        assert (await client.get(path)).status_code == 403
        await assign(grant_ids)
        assert (await client.get(path)).status_code == 200


async def test_revocation_blocks_submission_of_already_open_form(auth_app):
    record = await student(auth_app)
    await moderator(auth_app)
    await login(auth_app)
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        grant = await db.scalar(select(Permission).where(Permission.name == "users:update"))
        role_pk = role.id
        grant_ids = {item.id for item in role.permissions}
        target_id = grant.id
    data = {"display_name": "Moderator", "is_active": "1"}
    edit_path = f"/admin/roles/{role_pk}/edit"
    assert (
        await post(
            auth_app, edit_path, {**data, "permission_ids": list(map(str, grant_ids | {target_id}))}
        )
    ).status_code == 303
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app.app), base_url="http://testserver"
    ) as client:
        session = SimpleNamespace(client=client)
        await login(session, "moderator", "Moderator-password-123")
        path = f"/admin/users/{record['id']}/edit"
        token = await csrf(session, path)
        assert (
            await post(auth_app, edit_path, {**data, "permission_ids": list(map(str, grant_ids))})
        ).status_code == 303
        result = await client.post(
            path,
            data={
                **account_data(
                    [await role_id(auth_app, "student")],
                    full_name="Changed after revocation",
                    username=record["username"],
                    email=record["email"],
                    password="",
                ),
                "csrf_token": token,
            },
        )
        assert result.status_code == 403
    async with auth_app.factory() as db:
        assert (await db.get(User, record["id"])).full_name == record["full_name"]


async def test_refresh_discovers_resources_and_preserves_existing_data(auth_app):
    router = APIRouter()

    @router.get("/admin/reports", dependencies=[Depends(require_permission("reports:read"))])
    async def reports():
        return {"ok": True}

    auth_app.app.include_router(router)
    await moderator(auth_app)
    await login(auth_app)
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        role.permissions = []
        permission = await db.scalar(select(Permission).where(Permission.name == "users:read"))
        permission.display_name = "Custom user label"
        db.add(Permission(name="legacy:read", display_name="Legacy", module="Legacy"))
        await db.commit()
        count_before = await db.scalar(select(func.count()).select_from(Permission))
    assert (await post(auth_app, "/admin/permissions/refresh")).status_code == 303
    async with auth_app.factory() as db:
        report = await db.scalar(select(Permission).where(Permission.name == "reports:read"))
        assert report.display_name == "Read Reports"
        users = await db.scalar(select(Permission).where(Permission.name == "users:read"))
        assert users.display_name == "Custom user label"
        assert await db.scalar(select(Permission.id).where(Permission.name == "legacy:read"))
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        assert role.permissions == []
        assert await db.scalar(select(func.count()).select_from(Permission)) == count_before + 1
    assert (await post(auth_app, "/admin/permissions/refresh")).status_code == 303
    page = await auth_app.client.get("/admin/permissions")
    assert "0 new" in page.text
    async with auth_app.factory() as db:
        assert await db.scalar(select(func.count()).select_from(Permission)) == count_before + 1


async def test_refresh_requires_super_admin_and_csrf(auth_app):
    await login(auth_app)
    assert (await auth_app.client.post("/admin/permissions/refresh")).status_code == 403
    assert (await auth_app.client.get("/admin/permissions/refresh")).status_code == 405
    await post(auth_app, "/admin/logout")
    await moderator(auth_app)
    await login(auth_app, "moderator", "Moderator-password-123")
    page = await auth_app.client.get("/admin/permissions")
    assert "Refresh permissions" not in page.text
    assert (await post(auth_app, "/admin/permissions/refresh")).status_code == 403


async def test_moderator_uses_exact_permissions_from_role_form(auth_app):
    await moderator(auth_app)
    await login(auth_app)
    names = {
        "users:read",
        "profiles:read",
        "profiles:update",
        "roles:create",
        "roles:read",
        "roles:update",
        "roles:delete",
        "permissions:read",
        "permissions:update",
        "permissions:delete",
    }
    async with auth_app.factory() as db:
        grants = (await db.scalars(select(Permission).where(Permission.name.in_(names)))).all()
        permission_ids = [str(grant.id) for grant in grants]
        scratch = Permission(name="scratch:read", display_name="Read Scratch", module="Scratch")
        db.add(scratch)
        await db.commit()
        scratch_id = scratch.id
    result = await post(
        auth_app,
        f"/admin/roles/{await role_id(auth_app, 'moderator')}/edit",
        {
            "display_name": "Moderator",
            "is_active": "1",
            "permission_ids": permission_ids,
        },
    )
    assert result.status_code == 303
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app.app), base_url="http://testserver"
    ) as client:
        session = SimpleNamespace(client=client)
        await login(session, "moderator", "Moderator-password-123")
        dashboard = await client.get("/admin/")
        assert "Total users" not in dashboard.text
        assert "Active users" not in dashboard.text
        assert "Analytics access is not enabled for your role." in dashboard.text
        assert 'href="http://testserver/admin/analytics"' not in dashboard.text
        analytics = await client.get("/admin/analytics")
        assert analytics.status_code == 403 and "Daily signups" not in analytics.text
        roles = await client.get("/admin/roles")
        assert 'href="http://testserver/admin/roles/create"' in roles.text
        assert (await client.get("/admin/roles/create")).status_code == 200
        data = {"display_name": "Delegated", "is_active": "1"}
        result = await post(session, "/admin/roles/create", data)
        assert result.status_code == 303, result.text
        created = await role_id(auth_app, "delegated")
        roles = await client.get("/admin/roles")
        assert f"/admin/roles/{created}/edit" in roles.text
        assert 'aria-label="Delete Delegated"' in roles.text
        assert (await client.get(f"/admin/roles/{created}/edit")).status_code == 200
        assert (
            await post(
                session,
                f"/admin/roles/{created}/edit",
                {
                    **data,
                    "display_name": "Updated Delegated",
                },
            )
        ).status_code == 303
        assert (await post(session, f"/admin/roles/{created}/delete")).status_code == 303
        permissions = await client.get("/admin/permissions")
        assert f"/admin/permissions/{scratch_id}/edit" in permissions.text
        assert 'aria-label="Delete scratch:read"' in permissions.text
        assert 'href="http://testserver/admin/permissions/create"' not in permissions.text
        assert (await client.get(f"/admin/permissions/{scratch_id}/edit")).status_code == 200
        updated = await post(
            session,
            f"/admin/permissions/{scratch_id}/edit",
            {
                "name": "scratch:read",
                "display_name": "Updated Scratch",
                "module": "Scratch",
            },
        )
        assert updated.status_code == 303, updated.text
        assert (await post(session, f"/admin/permissions/{scratch_id}/delete")).status_code == 303
        assert (await client.get("/admin/permissions/create")).status_code == 403
    async with auth_app.factory() as db:
        assert await db.get(Permission, scratch_id) is None
        assert await db.get(Role, created) is None


async def test_custom_staff_role_can_sign_in_with_its_assigned_features(auth_app):
    async with auth_app.factory() as db:
        grant = await db.scalar(select(Permission).where(Permission.name == "notes:read"))
        role = Role(name="content_reviewer", display_name="Content Reviewer", permissions=[grant])
        db.add(
            User(
                full_name="Reviewer",
                username="reviewer",
                email="reviewer@example.com",
                password=await hash_password("Reviewer-password-123"),
                roles=[role],
            )
        )
        await db.commit()
    assert (await login(auth_app, "reviewer", "Reviewer-password-123")).status_code == 303
    assert (await auth_app.client.get("/admin/notes")).status_code == 200
    for path in ("/admin/users", "/admin/roles", "/admin/permissions", "/admin/analytics"):
        assert (await auth_app.client.get(path)).status_code == 403


@pytest.mark.parametrize(
    "key",
    [
        "roles:create",
        "roles:update",
        "roles:delete",
        "permissions:create",
        "permissions:update",
        "permissions:delete",
        "permissions:refresh",
    ],
)
async def test_delegated_write_permission_can_be_granted_and_revoked(auth_app, key):
    await moderator(auth_app)
    await login(auth_app)
    module, action = key.split(":")
    async with auth_app.factory() as db:
        permission = await db.scalar(select(Permission).where(Permission.name == key))
        grant_id = permission.id
        if module == "roles":
            target = Role(
                name="delegation_target", display_name="Delegation Target", permissions=[]
            )
            payload = {
                "display_name": "Updated Target",
                "is_active": "1",
            }
        else:
            target = Permission(
                name="delegation_target:read", display_name="Target", module="Target"
            )
            payload = {
                "name": "delegation_target:read",
                "display_name": "Updated Target",
                "module": "Target",
            }
        db.add(target)
        await db.commit()
        target_id = target.id
    path = (
        f"/admin/{module}/{action}"
        if action in {"create", "refresh"}
        else f"/admin/{module}/{target_id}/{'edit' if action == 'update' else 'delete'}"
    )
    role_path = f"/admin/roles/{await role_id(auth_app, 'moderator')}/edit"
    role_data = {"display_name": "Moderator", "is_active": "1"}
    assert (
        await post(auth_app, role_path, {**role_data, "permission_ids": [str(grant_id)]})
    ).status_code == 303
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app.app), base_url="http://testserver"
    ) as client:
        session = SimpleNamespace(client=client)
        await login(session, "moderator", "Moderator-password-123")
        if action in {"create", "update"}:
            assert (await client.get(path)).status_code == 200
        else:
            assert (await post(session, path)).status_code == 303
        assert (await post(auth_app, role_path, role_data)).status_code == 303
        assert (await post(session, path, payload)).status_code == 403
        if action in {"create", "update"}:
            assert (await client.get(path)).status_code == 403
        await post(session, "/admin/logout")
        assert (await login(session, "moderator", "Moderator-password-123")).status_code == 303
        assert (await post(session, path, payload)).status_code == 403


async def test_analytics_toggle_updates_overview_menu_and_login(auth_app):
    await moderator(auth_app)
    await login(auth_app)
    async with auth_app.factory() as db:
        grant_id = await db.scalar(select(Permission.id).where(Permission.name == "analytics:read"))
    role_path = f"/admin/roles/{await role_id(auth_app, 'moderator')}/edit"
    data = {"display_name": "Moderator", "is_active": "1"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app.app), base_url="http://testserver"
    ) as client:
        session = SimpleNamespace(client=client)
        await login(session, "moderator", "Moderator-password-123")
        for allowed in [True, False, True]:
            payload = {**data, "permission_ids": [str(grant_id)] if allowed else []}
            assert (await post(auth_app, role_path, payload)).status_code == 303
            page = await client.get("/admin/")
            assert ("Total users" in page.text) is allowed
            assert ('href="http://testserver/admin/analytics"' in page.text) is allowed
            assert ("Analytics access is not enabled for your role." in page.text) is not allowed
            assert "User access is not enabled for your role." in page.text
            assert (await client.get("/admin/users")).status_code == 403
            assert (await client.get("/admin/analytics")).status_code == (200 if allowed else 403)
            await post(session, "/admin/logout")
            await login(session, "moderator", "Moderator-password-123")
            assert (await client.get("/admin/analytics")).status_code == (200 if allowed else 403)


async def test_delegated_role_editor_cannot_grant_unassigned_access(auth_app):
    await moderator(auth_app)
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        role.permissions += (
            await db.scalars(
                select(Permission).where(
                    Permission.name.in_(["roles:create", "roles:update", "permissions:update"])
                )
            )
        ).all()
        analytics = await db.scalar(
            select(Permission.id).where(Permission.name == "analytics:read")
        )
        source = await db.scalar(select(Permission).where(Permission.name == "users:read"))
        source_id = source.id
        role_pk = role.id
        old_ids = [str(grant.id) for grant in role.permissions]
        await db.commit()
    await login(auth_app, "moderator", "Moderator-password-123")
    data = {"display_name": "Moderator", "is_active": "1"}
    assert (
        await post(
            auth_app,
            f"/admin/roles/{role_pk}/edit",
            {
                **data,
                "permission_ids": old_ids + [str(analytics)],
            },
        )
    ).status_code == 403
    assert (
        await post(
            auth_app,
            "/admin/roles/create",
            {
                **data,
                "display_name": "Escalated",
                "permission_ids": [str(analytics)],
            },
        )
    ).status_code == 403
    root_role = await role_id(auth_app, "super_admin")
    assert (await auth_app.client.get(f"/admin/roles/{root_role}/edit")).status_code == 403
    assert (
        await post(
            auth_app,
            f"/admin/roles/{root_role}/edit",
            {
                **data,
                "permission_ids": [],
            },
        )
    ).status_code == 403
    assert (
        await post(
            auth_app,
            f"/admin/permissions/{source_id}/edit",
            {
                "name": "analytics:export",
                "display_name": "Export",
                "module": "Analytics",
            },
        )
    ).status_code == 403
    async with auth_app.factory() as db:
        assert (await db.get(Permission, source_id)).name == "users:read"
        assert sorted(grant.id for grant in (await db.get(Role, role_pk)).permissions) == sorted(
            map(int, old_ids)
        )


async def test_delegated_user_create_permission_creates_student_account(auth_app):
    await moderator(auth_app)
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        role.permissions.append(
            await db.scalar(select(Permission).where(Permission.name == "users:create"))
        )
        await db.commit()
    await login(auth_app, "moderator", "Moderator-password-123")
    page = await auth_app.client.get("/admin/users/create")
    assert page.status_code == 200
    student_id = await role_id(auth_app, "student")
    assert f'name="role_ids" value="{student_id}"' in page.text
    assert (
        await post(auth_app, "/admin/users/create", account_data([student_id]))
    ).status_code == 303
    assert (
        await post(
            auth_app,
            "/admin/users/create",
            account_data(
                [await role_id(auth_app, "super_admin")],
                username="forged_staff",
                email="forged@example.com",
            ),
        )
    ).status_code == 403
    async with auth_app.factory() as db:
        user = await db.scalar(select(User).where(User.username == "new_user"))
        assert [role.name for role in user.roles] == ["student"]
        assert await db.scalar(select(User.id).where(User.username == "forged_staff")) is None


@pytest.mark.parametrize(
    ("display_name", "expected"),
    [
        ("Content Reviewer", "content_reviewer"),
        ("  Content -- Reviewer!  ", "content_reviewer"),
        ("Éditeur de contenu", "editeur_de_contenu"),
        ("123 Reviewers", "role_123_reviewers"),
        ("A" * 100, "a" * 50),
        ("সম্পাদক", "role"),
    ],
)
async def test_role_key_is_generated_from_display_name(auth_app, display_name, expected):
    await login(auth_app)
    page = await auth_app.client.get("/admin/roles/create")
    assert 'name="name"' not in page.text
    result = await post(
        auth_app,
        "/admin/roles/create",
        {
            "display_name": display_name,
            "is_active": "1",
        },
    )
    assert result.status_code == 303, result.text
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == expected))
        assert role.display_name == display_name.strip()
        assert len(role.name) <= 50


async def test_generated_role_keys_handle_duplicates_and_reserved_names(auth_app):
    await login(auth_app)
    for display_name in ["Content Reviewer", "Content-Reviewer", "Content Reviewer", "Student"]:
        result = await post(
            auth_app,
            "/admin/roles/create",
            {
                "display_name": display_name,
                "is_active": "1",
            },
        )
        assert result.status_code == 303, result.text
    async with auth_app.factory() as db:
        keys = set((await db.scalars(select(Role.name))).all())
        assert {"content_reviewer", "content_reviewer_2", "content_reviewer_3", "student_2"} <= keys
        assert (await db.scalar(select(Role).where(Role.name == "student"))).is_default


async def test_display_name_edit_preserves_role_key_memberships_and_grants(auth_app):
    user_id = await moderator(auth_app)
    await login(auth_app)
    async with auth_app.factory() as db:
        permission_id = await db.scalar(
            select(Permission.id).where(Permission.name == "notes:read")
        )
    data = {
        "display_name": "Content Reviewer",
        "is_active": "1",
        "permission_ids": [str(permission_id)],
    }
    assert (await post(auth_app, "/admin/roles/create", data)).status_code == 303
    role_pk = await role_id(auth_app, "content_reviewer")
    async with auth_app.factory() as db:
        user = await get_user(db, user_id)
        user.roles.append(await db.get(Role, role_pk))
        await db.commit()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app.app), base_url="http://testserver"
    ) as client:
        await login(SimpleNamespace(client=client), "moderator", "Moderator-password-123")
        assert (await client.get("/admin/notes")).status_code == 200
        result = await post(
            auth_app,
            f"/admin/roles/{role_pk}/edit",
            {
                **data,
                "display_name": "Senior Content Reviewer",
            },
        )
        assert result.status_code == 303, result.text
        assert (await client.get("/admin/notes")).status_code == 200
    async with auth_app.factory() as db:
        user = await get_user(db, user_id)
        role = await db.get(Role, role_pk)
        assert role.name == "content_reviewer" and role.display_name == "Senior Content Reviewer"
        assert role_pk in {assigned.id for assigned in user.roles}
        assert [grant.id for grant in role.permissions] == [permission_id]


@pytest.mark.parametrize("key", ["super_admin", "moderator", "student"])
async def test_builtin_role_display_name_edit_preserves_system_key(auth_app, key):
    await login(auth_app)
    role_pk = await role_id(auth_app, key)
    async with auth_app.factory() as db:
        role = await db.get(Role, role_pk)
        grants = [str(permission.id) for permission in role.permissions]
    result = await post(
        auth_app,
        f"/admin/roles/{role_pk}/edit",
        {
            "display_name": "Updated Display Name",
            "is_active": "1",
            "permission_ids": grants,
            **({"is_default": "1"} if key == "student" else {}),
        },
    )
    assert result.status_code == 303, result.text
    async with auth_app.factory() as db:
        assert (await db.get(Role, role_pk)).name == key


async def test_role_creation_rejects_a_manually_submitted_key(auth_app):
    await login(auth_app)
    result = await post(
        auth_app,
        "/admin/roles/create",
        {
            "display_name": "Content Reviewer",
            "name": "super_admin",
            "is_active": "1",
        },
    )
    assert result.status_code == 422
    async with auth_app.factory() as db:
        assert await db.scalar(select(func.count()).select_from(Role)) == 3

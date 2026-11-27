from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from test_admin import csrf, login, moderator, post, role_id, student
from test_profile_photos import image_bytes

from app.models import Permission, StudyLevel, Subject, University, UserProfile

RESOURCES = [
    ("study-levels", "study_levels", StudyLevel),
    ("universities", "universities", University),
    ("subjects", "subjects", Subject),
]


@pytest.mark.parametrize(("path", "key", "model"), RESOURCES)
async def test_setup_crud_search_activation_and_duplicates(auth_app, path, key, model):
    await login(auth_app)
    base = f"/admin/setup/{path}"
    assert (await auth_app.client.get(base)).status_code == 200
    assert (await auth_app.client.get(base + "/create")).status_code == 200
    payload = {"name": "Example Choice", "is_active": "1"}
    if model is University:
        payload["acronym"] = "ec"
    result = await post(auth_app, base + "/create", payload)
    assert result.status_code == 303, result.text
    async with auth_app.factory() as db:
        record = await db.scalar(select(model).where(model.name == "Example Choice"))
        record_id = record.id
        if model is University:
            assert record.acronym == "EC"
    assert (
        await post(auth_app, base + "/create", {**payload, "name": "example choice"})
    ).status_code == 409
    assert (await auth_app.client.get(base + "?q=Example")).status_code == 200
    assert (await auth_app.client.get(f"{base}/{record_id}/edit")).status_code == 200
    options = await auth_app.client.get(base + "/options?q=Example")
    assert options.status_code == 200
    assert options.json()["results"][0]["id"] == record_id
    if model is University:
        options = await auth_app.client.get(base + "/options?q=EC")
        assert options.json()["results"] == [{"id": record_id, "text": "Example Choice (EC)"}]
    result = await post(auth_app, f"{base}/{record_id}/edit", {**payload, "is_active": "0"})
    assert result.status_code == 303, result.text
    assert (await auth_app.client.get(base + "/options?q=Example")).json()["results"] == []
    assert "Inactive" in (await auth_app.client.get(base)).text
    assert (await post(auth_app, f"{base}/{record_id}/delete")).status_code == 303
    assert (await auth_app.client.get(f"{base}/{record_id}/edit")).status_code == 404


@pytest.mark.parametrize(("path", "key", "model"), RESOURCES)
async def test_setup_writes_require_csrf_and_each_assigned_permission(auth_app, path, key, model):
    await moderator(auth_app)
    await login(auth_app)
    base = f"/admin/setup/{path}"
    assert (
        await auth_app.client.post(base + "/create", data={"name": "Forged"})
    ).status_code == 403
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app.app), base_url="http://testserver"
    ) as client:
        session = SimpleNamespace(client=client)
        await login(session, "moderator", "Moderator-password-123")
        assert (await client.get(base)).status_code == 403
        dashboard = await client.get("/admin/")
        assert 'class="nav-group"' not in dashboard.text
        async with auth_app.factory() as db:
            grant_id = await db.scalar(
                select(Permission.id).where(Permission.name == f"{key}:read")
            )
        role_path = f"/admin/roles/{await role_id(auth_app, 'moderator')}/edit"
        data = {"display_name": "Moderator", "is_active": "1", "permission_ids": [str(grant_id)]}
        assert (await post(auth_app, role_path, data)).status_code == 303
        page = await client.get(base)
        assert page.status_code == 200 and 'class="nav-group"' in page.text
        assert f"/admin/setup/{path}/create" not in page.text
        assert (await client.get(base + "/create")).status_code == 403
        assert (await post(session, base + "/create", {"name": "Denied"})).status_code == 403
        assert (await client.get(base + "/options")).status_code == 200
        assert (await post(auth_app, role_path, {**data, "permission_ids": []})).status_code == 303
        assert (await client.get(base)).status_code == 403
        assert (await client.get(base + "/options")).status_code == 403


async def profile_records(context):
    async with context.factory() as db:
        records = [
            StudyLevel(name="Diploma"),
            University(name="University of Dhaka", acronym="DU"),
            Subject(name="Computer Science"),
        ]
        db.add_all(records)
        await db.commit()
        return dict(
            zip(
                ["study_level_id", "university_id", "subject_id"], [record.id for record in records]
            )
        )


async def test_profile_searchable_choices_save_reload_clear_and_protect_references(auth_app):
    record = await student(auth_app)
    ids = await profile_records(auth_app)
    await login(auth_app)
    path = f"/admin/users/{record['id']}/profile"
    page = await auth_app.client.get(path)
    assert page.text.count("data-searchable-select") == 3
    assert 'name="University ID"' not in page.text
    result = await post(auth_app, path, {**ids, "academic_year": "2026"})
    assert result.status_code == 303, result.text
    page = await auth_app.client.get(path)
    for label in ["Diploma", "University of Dhaka (DU)", "Computer Science"]:
        assert label in page.text
    for url, field in [
        ("study-levels", "study_level_id"),
        ("universities", "university_id"),
        ("subjects", "subject_id"),
    ]:
        result = await post(auth_app, f"/admin/setup/{url}/{ids[field]}/delete")
        assert result.status_code == 409 and "Deactivate it instead" in result.text
    assert (
        await post(auth_app, path, {"study_level_id": "", "university_id": "", "subject_id": ""})
    ).status_code == 303
    async with auth_app.factory() as db:
        profile = await db.scalar(select(UserProfile).where(UserProfile.user_id == record["id"]))
        assert (
            profile.study_level_id is None
            and profile.university_id is None
            and profile.subject_id is None
        )


@pytest.mark.parametrize(("path", "key", "model"), RESOURCES)
async def test_inactive_and_invalid_choices_cannot_be_forged(auth_app, path, key, model):
    record = await student(auth_app)
    async with auth_app.factory() as db:
        inactive = model(name="Inactive Choice", is_active=False)
        db.add(inactive)
        await db.commit()
        inactive_id = inactive.id
    field = {StudyLevel: "study_level_id", University: "university_id", Subject: "subject_id"}[
        model
    ]
    await login(auth_app)
    profile_path = f"/admin/users/{record['id']}/profile"
    for invalid in [inactive_id, 999999, "not-an-id"]:
        result = await post(auth_app, profile_path, {field: str(invalid)})
        assert result.status_code == 422, result.text
    payload = {
        "full_name": "New Student",
        "username": "new_student",
        "email": "new@student.example",
        "password": "Student-password-123",
        "profile": {field: inactive_id},
    }
    assert (await auth_app.client.post("/api/v1/auth/signup", json=payload)).status_code == 422
    async with auth_app.factory() as db:
        profile = await db.scalar(select(UserProfile).where(UserProfile.user_id == record["id"]))
        assert getattr(profile, field) is None


async def test_existing_inactive_selection_is_preserved_but_not_offered(auth_app):
    record = await student(auth_app)
    ids = await profile_records(auth_app)
    await login(auth_app)
    path = f"/admin/users/{record['id']}/profile"
    assert (await post(auth_app, path, ids)).status_code == 303
    async with auth_app.factory() as db:
        university = await db.get(University, ids["university_id"])
        university.is_active = False
        await db.commit()
    page = await auth_app.client.get(path)
    assert "saved selection is inactive" in page.text
    options = await auth_app.client.get("/admin/setup/universities/options?q=Dhaka")
    assert options.json()["results"] == []
    assert (await post(auth_app, path, {**ids, "bio": "Other details changed"})).status_code == 303
    async with auth_app.factory() as db:
        profile = await db.scalar(select(UserProfile).where(UserProfile.user_id == record["id"]))
        assert (
            profile.university_id == ids["university_id"] and profile.bio == "Other details changed"
        )


async def test_lookup_search_is_paginated_and_profile_editors_can_use_it(auth_app):
    async with auth_app.factory() as db:
        db.add_all(Subject(name=f"Subject {index:02}") for index in range(24))
        db.add(Subject(name="Subject inactive", is_active=False))
        await db.commit()
    await moderator(auth_app)
    await login(auth_app, "moderator", "Moderator-password-123")
    assert (await auth_app.client.get("/admin/setup/subjects")).status_code == 403
    first = (await auth_app.client.get("/admin/setup/subjects/options?q=Subject")).json()
    second = (await auth_app.client.get("/admin/setup/subjects/options?q=Subject&page=2")).json()
    assert len(first["results"]) == 20 and first["pagination"]["more"]
    assert len(second["results"]) == 4 and not second["pagination"]["more"]
    assert not ({row["id"] for row in first["results"]} & {row["id"] for row in second["results"]})


async def test_new_setup_permissions_are_discovered(auth_app):
    from app.permissions.catalog import discover_permissions

    names = discover_permissions(auth_app.app)
    for key in ["study_levels", "universities", "subjects"]:
        assert all(f"{key}:{action}" in names for action in ["create", "read", "update", "delete"])


async def test_student_signup_accepts_active_setup_ids(auth_app):
    ids = await profile_records(auth_app)
    response = await auth_app.client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Setup Student",
            "username": "setup_student",
            "email": "setup@example.com",
            "password": "Student-password-123",
            "profile": ids,
        },
    )
    assert response.status_code == 201, response.text
    profile = response.json()["data"]["profile"]
    assert all(profile[field] == selected for field, selected in ids.items())
    assert profile["study_level"] == "diploma"


async def upload_logo(context, path, content, *, name="Logo University", filename="logo.png"):
    return await context.client.post(
        path,
        data={"csrf_token": await csrf(context), "name": name, "acronym": "lu", "is_active": "1"},
        files={"logo": (filename, content, "application/octet-stream")},
    )


@pytest.mark.parametrize("format", ["PNG", "JPEG", "WEBP"])
async def test_university_logo_create_keep_replace_and_delete(auth_app, format):
    await login(auth_app)
    base = "/admin/setup/universities"
    page = await auth_app.client.get(base + "/create")
    assert 'name="logo"' in page.text and 'enctype="multipart/form-data"' in page.text
    content = image_bytes(format)
    result = await upload_logo(auth_app, base + "/create", content, filename="../../unsafe.php")
    assert result.status_code == 303, result.text
    async with auth_app.factory() as db:
        record = await db.scalar(select(University).where(University.name == "Logo University"))
        record_id, old = record.id, record.logo
        assert record.acronym == "LU" and old.startswith("logo/")
    storage = auth_app.app.state.file_storage
    assert storage.path(old).read_bytes() == content
    response = await auth_app.client.get(storage.url(old))
    assert response.status_code == 200 and response.content == content
    edit_path = f"{base}/{record_id}/edit"
    assert storage.url(old) in (await auth_app.client.get(edit_path)).text
    assert storage.url(old) in (await auth_app.client.get(base)).text
    assert (await post(auth_app, edit_path, {"name": "Renamed University"})).status_code == 303
    assert (await upload_logo(auth_app, edit_path, b"", filename="")).status_code == 303
    async with auth_app.factory() as db:
        assert (await db.get(University, record_id)).logo == old
    assert (await upload_logo(auth_app, edit_path, image_bytes("WEBP"))).status_code == 303
    async with auth_app.factory() as db:
        new = (await db.get(University, record_id)).logo
    assert new != old and storage.path(new).is_file() and not storage.path(old).exists()
    assert (await auth_app.client.get(storage.url(old))).status_code == 404
    assert (await post(auth_app, f"{base}/{record_id}/delete")).status_code == 303
    assert not storage.path(new).exists()


@pytest.mark.parametrize("content", [b"", b"not an image", image_bytes("GIF"), image_bytes()[:-12]])
async def test_university_invalid_logo_does_not_create_record_or_file(auth_app, content):
    await login(auth_app)
    result = await upload_logo(auth_app, "/admin/setup/universities/create", content)
    assert result.status_code == 422, result.text
    async with auth_app.factory() as db:
        assert (
            await db.scalar(select(University).where(University.name == "Logo University")) is None
        )
    assert list((auth_app.app.state.file_storage.root / "logo").iterdir()) == []


async def test_university_logo_size_validation_and_duplicate_rollback(auth_app, monkeypatch):
    from app.admin.services import setup

    await login(auth_app)
    base = "/admin/setup/universities"
    assert (await upload_logo(auth_app, base + "/create", image_bytes())).status_code == 303
    async with auth_app.factory() as db:
        record = await db.scalar(select(University).where(University.name == "Logo University"))
        record_id, old = record.id, record.logo
    storage = auth_app.app.state.file_storage
    # A duplicate INSERT fails after saving the upload; the new file must be removed.
    assert (await upload_logo(auth_app, base + "/create", image_bytes())).status_code == 409
    assert list((storage.root / "logo").iterdir()) == [storage.path(old)]
    assert (
        await upload_logo(auth_app, base + "/create", image_bytes(), name="")
    ).status_code == 422
    monkeypatch.setattr(setup, "LOGO_MAX_BYTES", 1024)
    response = await upload_logo(auth_app, f"{base}/{record_id}/edit", image_bytes() + b"x" * 1024)
    assert response.status_code == 413, response.text
    assert storage.url(old) in response.text
    async with auth_app.factory() as db:
        assert (await db.get(University, record_id)).logo == old
    assert list((storage.root / "logo").iterdir()) == [storage.path(old)]


async def test_referenced_university_keeps_logo_when_delete_is_rejected(auth_app):
    student_record = await student(auth_app)
    await login(auth_app)
    base = "/admin/setup/universities"
    assert (await upload_logo(auth_app, base + "/create", image_bytes())).status_code == 303
    async with auth_app.factory() as db:
        record = await db.scalar(select(University).where(University.name == "Logo University"))
        record_id, key = record.id, record.logo
        profile = await db.scalar(
            select(UserProfile).where(UserProfile.user_id == student_record["id"])
        )
        profile.university_id = record_id
        await db.commit()
    assert (await post(auth_app, f"{base}/{record_id}/delete")).status_code == 409
    assert auth_app.app.state.file_storage.path(key).is_file()
    async with auth_app.factory() as db:
        assert (await db.get(University, record_id)).logo == key


async def test_logo_upload_requires_csrf_permission_and_rejects_manual_path(auth_app):
    await login(auth_app)
    base = "/admin/setup/universities/create"
    assert (
        await auth_app.client.post(base, files={"logo": ("logo.png", image_bytes())})
    ).status_code == 403
    assert (
        await post(auth_app, base, {"name": "Forged", "logo": "../other.png"})
    ).status_code == 422
    await moderator(auth_app)
    await login(auth_app, "moderator", "Moderator-password-123")
    assert (await upload_logo(auth_app, base, image_bytes())).status_code == 403
    assert list((auth_app.app.state.file_storage.root / "logo").iterdir()) == []

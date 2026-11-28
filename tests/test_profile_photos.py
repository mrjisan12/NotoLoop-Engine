import io
from pathlib import Path

import pytest
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import select
from test_admin import csrf, login, moderator, post, student

from app.admin.services import users
from app.core.config import settings
from app.models import Role, UserProfile


def image_bytes(format="PNG"):
    output = io.BytesIO()
    Image.new("RGB", (24, 24), "#15725b").save(output, format=format)
    return output.getvalue()


async def upload(context, user_id, content, filename="photo.png", data=None):
    return await context.client.post(
        f"/admin/users/{user_id}/profile",
        data={"csrf_token": await csrf(context), **(data or {})},
        files={"profile_photo": (filename, content, "application/octet-stream")},
    )


async def photo_key(context, user_id):
    async with context.factory() as db:
        profile = await db.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
        return profile.profile_photo


@pytest.mark.parametrize(
    ("format", "extension"), [("JPEG", "jpg"), ("PNG", "png"), ("WEBP", "webp")]
)
async def test_upload_stores_valid_image_and_serves_preview(auth_app, format, extension):
    record = await student(auth_app)
    await login(auth_app)
    page = await auth_app.client.get(f"/admin/users/{record['id']}/profile")
    assert 'enctype="multipart/form-data"' in page.text and 'type="file"' in page.text
    assert "Profile photo path" not in page.text
    content = image_bytes(format)
    response = await upload(
        auth_app, record["id"], content, "../../unsafe.php", {"academic_year": "2029"}
    )
    assert response.status_code == 303, response.text
    key = await photo_key(auth_app, record["id"])
    storage = auth_app.app.state.file_storage
    assert key.startswith(f"profile_photo/{record['id']}_") and key.endswith(f".{extension}")
    assert storage.path(key).read_bytes() == content
    public = await auth_app.client.get(storage.url(key))
    assert public.status_code == 200 and public.content == content
    assert public.headers["content-type"].startswith("image/")
    page = await auth_app.client.get(f"/admin/users/{record['id']}/profile")
    assert storage.url(key) in page.text
    async with auth_app.factory() as db:
        profile = await db.scalar(select(UserProfile).where(UserProfile.user_id == record["id"]))
        assert profile.academic_year == "2029"


async def test_no_file_keeps_photo_and_replacement_removes_old_file(auth_app):
    record = await student(auth_app)
    await login(auth_app)
    assert (await upload(auth_app, record["id"], image_bytes())).status_code == 303
    old = await photo_key(auth_app, record["id"])
    path = f"/admin/users/{record['id']}/profile"
    assert (await post(auth_app, path, {"bio": "Updated biography"})).status_code == 303
    assert await photo_key(auth_app, record["id"]) == old
    assert (await upload(auth_app, record["id"], b"", filename="")).status_code == 303
    assert await photo_key(auth_app, record["id"]) == old
    assert (await upload(auth_app, record["id"], image_bytes("JPEG"))).status_code == 303
    new = await photo_key(auth_app, record["id"])
    assert new != old and auth_app.app.state.file_storage.path(new).is_file()
    assert not auth_app.app.state.file_storage.path(old).exists()


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not-an-image",
        b'<svg xmlns="http://www.w3.org/2000/svg"></svg>',
        image_bytes("GIF"),
        image_bytes()[:-12],
    ],
)
async def test_invalid_image_is_rejected_without_writing_files(auth_app, content):
    record = await student(auth_app)
    await login(auth_app)
    response = await upload(auth_app, record["id"], content)
    assert response.status_code == 422, response.text
    assert await photo_key(auth_app, record["id"]) is None
    assert list((auth_app.app.state.file_storage.root / "profile_photo").iterdir()) == []


async def test_file_size_limit_is_enforced(auth_app, monkeypatch):
    record = await student(auth_app)
    await login(auth_app)
    monkeypatch.setattr(settings, "PROFILE_PHOTO_MAX_BYTES", 1024)
    response = await upload(auth_app, record["id"], image_bytes() + b"x" * 1024)
    assert response.status_code == 413
    assert await photo_key(auth_app, record["id"]) is None


async def test_invalid_profile_choices_do_not_leave_uploaded_files(auth_app):
    record = await student(auth_app)
    await login(auth_app)
    response = await upload(auth_app, record["id"], image_bytes(), data={"institution_id": "999999"})
    assert response.status_code == 422
    assert list((auth_app.app.state.file_storage.root / "profile_photo").iterdir()) == []


async def test_upload_requires_csrf_and_profile_permission(auth_app):
    record = await student(auth_app)
    await login(auth_app)
    response = await auth_app.client.post(
        f"/admin/users/{record['id']}/profile",
        files={"profile_photo": ("photo.png", image_bytes(), "image/png")},
    )
    assert response.status_code == 403
    await moderator(auth_app)
    async with auth_app.factory() as db:
        role = await db.scalar(select(Role).where(Role.name == "moderator"))
        role.permissions = []
        await db.commit()
    await login(auth_app, "moderator", "Moderator-password-123")
    assert (await upload(auth_app, record["id"], image_bytes())).status_code == 403
    assert list((auth_app.app.state.file_storage.root / "profile_photo").iterdir()) == []


async def test_database_failure_cleans_new_file_and_preserves_previous_photo(auth_app, monkeypatch):
    record = await student(auth_app)
    await login(auth_app)
    assert (await upload(auth_app, record["id"], image_bytes())).status_code == 303
    old = await photo_key(auth_app, record["id"])

    async def failed_commit(db, message):
        await db.rollback()
        raise HTTPException(409, "Simulated database conflict")

    monkeypatch.setattr(users, "commit", failed_commit)
    response = await upload(auth_app, record["id"], image_bytes("JPEG"))
    assert response.status_code == 409, response.text
    assert await photo_key(auth_app, record["id"]) == old
    files = list((auth_app.app.state.file_storage.root / "profile_photo").iterdir())
    assert files == [auth_app.app.state.file_storage.path(old)]


async def test_photo_path_cannot_be_set_manually(auth_app):
    record = await student(auth_app)
    await login(auth_app)
    result = await post(
        auth_app, f"/admin/users/{record['id']}/profile", {"profile_photo": "../other.png"}
    )
    assert result.status_code == 422
    assert await photo_key(auth_app, record["id"]) is None


async def test_storage_backend_can_be_replaced_without_changing_upload_handler(auth_app):
    class MemoryStorage:
        def __init__(self):
            self.files = {}

        async def put(self, key, content):
            self.files[key] = content

        async def delete(self, key):
            self.files.pop(key, None)

        def url(self, key):
            return f"https://images.example.invalid/{key}" if key else None

    record = await student(auth_app)
    await login(auth_app)
    storage = MemoryStorage()
    auth_app.app.state.file_storage = storage
    assert (await upload(auth_app, record["id"], image_bytes())).status_code == 303
    key = await photo_key(auth_app, record["id"])
    assert key in storage.files and not Path(key).is_absolute()
    page = await auth_app.client.get(f"/admin/users/{record['id']}/profile")
    assert storage.url(key) in page.text

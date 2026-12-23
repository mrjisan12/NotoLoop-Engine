import io
import json

import pytest
from PIL import Image

from tests.test_auth import API_HEADERS, register_and_verify


def _cover_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (600, 340), color="#003366").save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_blog_crud_html_sanitization_ownership_and_public_endpoints(auth_app):
    author = await register_and_verify(
        auth_app,
        email="blog_author@nsu.edu.bd",
        name="Tariq Ahmed",
        username="tariq_a",
    )
    other = await register_and_verify(
        auth_app,
        email="blog_other@bracu.ac.bd",
        name="Other Reader",
        username="other_r",
    )
    author_headers = {**API_HEADERS, "Authorization": f"Bearer {author['access_token']}"}
    other_headers = {**API_HEADERS, "Authorization": f"Bearer {other['access_token']}"}

    async with auth_app.factory() as db:
        from app.models import User

        u = await db.get(User, author["user"]["id"])
        u.is_profile_approved = True
        await db.commit()

    # 1. Create blog post with rich text + XSS attempt + tags + cover image
    create_res = await auth_app.client.post(
        "/api/v1/my-blogs",
        headers=author_headers,
        data={
            "title": "How to Ace CSE110 Midterms",
            "category": "Exam Prep",
            "excerpt": "Practical revision steps for first-year CS students.",
            "content": '<h2>Start Early</h2><p>Practice <strong>past papers</strong>.</p><script>alert("xss")</script>',
            "tags": json.dumps(["NSU", "CSE110", "Midterm"]),
            "is_published": "true",
        },
        files={"cover_image": ("cover.png", _cover_png(), "image/png")},
    )
    assert create_res.status_code == 201, create_res.text
    blog = create_res.json()["data"]
    assert blog["title"] == "How to Ace CSE110 Midterms"
    assert blog["tags"] == ["NSU", "CSE110", "Midterm"]
    assert blog["cover_image_url"].startswith("/storage/blog_cover/")
    assert "<script>" not in blog["content"]
    assert "<h2>Start Early</h2>" in blog["content"]
    assert blog["author"]["name"] == "Tariq Ahmed"

    blog_id = blog["id"]
    slug = blog["slug"]

    # 2. Public list & detail endpoints return the published blog
    list_res = await auth_app.client.get("/api/v1/blogs", headers=API_HEADERS)
    assert list_res.status_code == 200
    assert list_res.json()["data"]["total"] == 1
    assert list_res.json()["data"]["items"][0]["slug"] == slug

    detail_res = await auth_app.client.get(f"/api/v1/blogs/{slug}", headers=API_HEADERS)
    assert detail_res.status_code == 200
    assert detail_res.json()["data"]["id"] == blog_id

    # 3. Ownership check: another student cannot edit or delete
    forbid_edit = await auth_app.client.patch(
        f"/api/v1/my-blogs/{blog_id}",
        headers=other_headers,
        data={"title": "Hijacked Title"},
    )
    assert forbid_edit.status_code == 403

    forbid_del = await auth_app.client.delete(
        f"/api/v1/my-blogs/{blog_id}",
        headers=other_headers,
    )
    assert forbid_del.status_code == 403

    # 4. Author edits blog & deletes it
    edit_res = await auth_app.client.patch(
        f"/api/v1/my-blogs/{blog_id}",
        headers=author_headers,
        data={
            "title": "How to Ace CSE110 Midterms (Updated)",
            "tags": "NSU, Finals",
        },
    )
    assert edit_res.status_code == 200, edit_res.text
    assert edit_res.json()["data"]["title"] == "How to Ace CSE110 Midterms (Updated)"
    assert edit_res.json()["data"]["tags"] == ["NSU", "Finals"]

    my_list = await auth_app.client.get("/api/v1/my-blogs", headers=author_headers)
    assert my_list.status_code == 200
    assert len(my_list.json()["data"]) == 1

    del_res = await auth_app.client.delete(f"/api/v1/my-blogs/{blog_id}", headers=author_headers)
    assert del_res.status_code == 200

    after_del = await auth_app.client.get(f"/api/v1/blogs/{slug}", headers=API_HEADERS)
    assert after_del.status_code == 404

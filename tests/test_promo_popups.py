import io
import re

import pytest
from PIL import Image

from tests.test_auth import API_HEADERS, admin_login


def _csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML"
    return match.group(1)


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 500), color="#003366").save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_admin_promo_popup_crud_and_public_endpoint(auth_app):
    # Initially no active promo popup
    empty_res = await auth_app.client.get("/api/v1/promo-popup", headers=API_HEADERS)
    assert empty_res.status_code == 200
    assert empty_res.json()["data"] is None

    await admin_login(auth_app)
    list_page = await auth_app.client.get("/admin/promo-popups")
    assert list_page.status_code == 200
    assert "Promo Popups" in list_page.text

    create_page = await auth_app.client.get("/admin/promo-popups/new")
    assert create_page.status_code == 200
    token = _csrf(create_page.text)

    # Create active promo popup with image + link
    create_res = await auth_app.client.post(
        "/admin/promo-popups/new",
        data={
            "csrf_token": token,
            "title": "Free Registration Offer",
            "link": "/signup",
            "is_active": "1",
        },
        files={"image": ("promo.png", _png_bytes(), "image/png")},
        follow_redirects=False,
    )
    assert create_res.status_code == 303

    # Public endpoint returns the active promo popup
    pub_res = await auth_app.client.get("/api/v1/promo-popup", headers=API_HEADERS)
    assert pub_res.status_code == 200, pub_res.text
    promo = pub_res.json()["data"]
    assert promo is not None
    assert promo["title"] == "Free Registration Offer"
    assert promo["link"] == "/signup"
    assert promo["is_active"] is True
    assert promo["image_url"].startswith("/storage/promo_popup/")

    # Verify the mounted static route actually serves the uploaded promo image
    img_res = await auth_app.client.get(promo["image_url"])
    assert img_res.status_code == 200
    assert img_res.headers["content-type"].startswith("image/")

    # Verify admin users list renders cleanly
    users_page = await auth_app.client.get("/admin/users")
    assert users_page.status_code == 200

    promo_id = promo["id"]

    # Toggle inactive -> public endpoint returns None (cache invalidated)
    list_after = await auth_app.client.get("/admin/promo-popups")
    toggle_token = _csrf(list_after.text)
    toggle_res = await auth_app.client.post(
        f"/admin/promo-popups/{promo_id}/toggle",
        data={"csrf_token": toggle_token},
        follow_redirects=False,
    )
    assert toggle_res.status_code == 303

    paused_res = await auth_app.client.get("/api/v1/promo-popup", headers=API_HEADERS)
    assert paused_res.status_code == 200
    assert paused_res.json()["data"] is None

    # Edit title, clear link, re-activate
    edit_page = await auth_app.client.get(f"/admin/promo-popups/{promo_id}/edit")
    assert edit_page.status_code == 200
    edit_token = _csrf(edit_page.text)
    edit_res = await auth_app.client.post(
        f"/admin/promo-popups/{promo_id}/edit",
        data={
            "csrf_token": edit_token,
            "title": "Updated Offer Banner",
            "link": "",
            "is_active": "1",
        },
        follow_redirects=False,
    )
    assert edit_res.status_code == 303

    updated_pub = await auth_app.client.get("/api/v1/promo-popup", headers=API_HEADERS)
    assert updated_pub.status_code == 200
    updated_data = updated_pub.json()["data"]
    assert updated_data["title"] == "Updated Offer Banner"
    assert updated_data["link"] is None
    assert updated_data["is_active"] is True

    # Delete promo popup
    list_before_del = await auth_app.client.get("/admin/promo-popups")
    del_token = _csrf(list_before_del.text)
    del_res = await auth_app.client.post(
        f"/admin/promo-popups/{promo_id}/delete",
        data={"csrf_token": del_token},
        follow_redirects=False,
    )
    assert del_res.status_code == 303

    after_del = await auth_app.client.get("/api/v1/promo-popup", headers=API_HEADERS)
    assert after_del.status_code == 200
    assert after_del.json()["data"] is None

import re

import pytest

from tests.test_auth import API_HEADERS, admin_login


def _csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML"
    return match.group(1)


@pytest.mark.asyncio
async def test_contact_request_api_and_admin_new_badge_lifecycle(auth_app):
    await admin_login(auth_app)

    # 1. Initially no unread contact requests -> no red "New" tag in sidebar
    dash_before = await auth_app.client.get("/admin/")
    assert dash_before.status_code == 200
    assert "Contact Request" in dash_before.text
    assert ">New</span>" not in dash_before.text

    # 2. Visitor submits Contact Us form via POST /api/v1/contact
    post_res = await auth_app.client.post(
        "/api/v1/contact",
        json={
            "name": "Nadia Islam",
            "email": "nadia@nsu.edu.bd",
            "query": "My payment succeeded but I need help downloading the PDF.",
        },
        headers=API_HEADERS,
    )
    assert post_res.status_code == 201, post_res.text
    contact_id = post_res.json()["data"]["id"]
    assert post_res.json()["data"]["is_read"] is False

    # 3. Admin panel now shows red "New" tag next to Contact Request + lists the inquiry
    list_page = await auth_app.client.get("/admin/contact-requests")
    assert list_page.status_code == 200
    assert ">New</span>" in list_page.text
    assert "Nadia Islam" in list_page.text
    assert "nadia@nsu.edu.bd" in list_page.text
    assert "My payment succeeded" in list_page.text

    # 4. Admin marks request as read -> red "New" tag disappears
    token = _csrf(list_page.text)
    toggle_res = await auth_app.client.post(
        f"/admin/contact-requests/{contact_id}/toggle-read",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert toggle_res.status_code == 303

    after_read = await auth_app.client.get("/admin/contact-requests")
    assert after_read.status_code == 200
    assert ">New</span>" not in after_read.text

import re

import pytest
from sqlalchemy import select

from app.models import Suggestion
from tests.test_auth import API_HEADERS, admin_login, register_and_verify


def _csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML"
    return match.group(1)


@pytest.mark.asyncio
async def test_suggestion_box_guest_and_authenticated_plus_admin_panel(auth_app):
    # 1. Guest (not logged in) submits suggestion -> NULL user fields in DB
    guest_res = await auth_app.client.post(
        "/api/v1/suggestions",
        json={"rating": 4, "description": "Please add dark mode for PDF reader."},
        headers=API_HEADERS,
    )
    assert guest_res.status_code == 201, guest_res.text
    guest_data = guest_res.json()["data"]
    assert guest_data["user_id"] is None
    assert guest_data["user_name"] is None
    assert guest_data["user_email"] is None
    assert guest_data["rating"] == 4

    # 2. Logged-in student submits suggestion -> user_name & user_email captured
    student = await register_and_verify(
        auth_app,
        email="suggest_student@nsu.edu.bd",
        name="Ayesha Rahman",
        username="ayesha_r",
    )
    student_headers = {
        **API_HEADERS,
        "Authorization": f"Bearer {student['access_token']}",
    }
    auth_res = await auth_app.client.post(
        "/api/v1/suggestions",
        json={"rating": 5, "description": "Love the quick search by university!"},
        headers=student_headers,
    )
    assert auth_res.status_code == 201, auth_res.text
    auth_data = auth_res.json()["data"]
    assert auth_data["user_id"] == student["user"]["id"]
    assert auth_data["user_name"] == "Ayesha Rahman"
    assert auth_data["user_email"] == "suggest_student@nsu.edu.bd"

    # Verify DB NULL values directly
    async with auth_app.factory() as db:
        guest_row = await db.scalar(select(Suggestion).where(Suggestion.id == guest_data["id"]))
        assert guest_row is not None
        assert guest_row.user_id is None
        assert guest_row.user_name is None
        assert guest_row.user_email is None

    # 3. Admin panel Suggestions Box shows "Unknown user" for guest + user name/email for logged-in
    await admin_login(auth_app)
    admin_page = await auth_app.client.get("/admin/suggestions")
    assert admin_page.status_code == 200
    assert "Suggestions Box" in admin_page.text
    assert "Unknown user" in admin_page.text
    assert "Ayesha Rahman" in admin_page.text
    assert "suggest_student@nsu.edu.bd" in admin_page.text
    assert ">New</span>" in admin_page.text

    # Mark all suggestions as read -> red "New" tag disappears
    token = _csrf(admin_page.text)
    mark_res = await auth_app.client.post(
        "/admin/suggestions/mark-all-read",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert mark_res.status_code == 303
    after_read = await auth_app.client.get("/admin/suggestions")
    assert after_read.status_code == 200
    assert ">New</span>" not in after_read.text

    # 4. Admin can delete a suggestion
    token = _csrf(after_read.text)
    del_res = await auth_app.client.post(
        f"/admin/suggestions/{guest_data['id']}/delete",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert del_res.status_code == 303

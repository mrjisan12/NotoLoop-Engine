import pytest
from sqlalchemy import func, select

from app.models import ChatbotFaq
from tests.test_auth import API_HEADERS, admin_login


@pytest.mark.asyncio
async def test_chatbot_seeded_knowledge_base_hybrid_search_and_admin_crud(auth_app):
    # 1. Seeder automatically imported all Q&As from knowledge_base/*.docx
    async with auth_app.factory() as db:
        total = await db.scalar(select(func.count(ChatbotFaq.id)))
        assert total >= 80

    # 2. Greeting works naturally
    greet_res = await auth_app.client.post(
        "/api/v1/chatbot/ask",
        json={"message": "Assalamu alaikum"},
        headers=API_HEADERS,
    )
    assert greet_res.status_code == 200
    assert greet_res.json()["data"]["category"] == "Greeting"

    # 3. English natural language question matches FAQ
    pw_res = await auth_app.client.post(
        "/api/v1/chatbot/ask",
        json={"message": "I forgot my password, how do I reset it?"},
        headers=API_HEADERS,
    )
    assert pw_res.status_code == 200
    pw_data = pw_res.json()["data"]
    assert pw_data["matched_code"] == "NL-ACC-009"
    assert "Forgot Password" in pw_data["reply"]
    assert len(pw_data["follow_up_questions"]) >= 1

    # 4. Banglish query matches OTP / selling FAQ via synonym expansion + fuzzy hybrid
    otp_res = await auth_app.client.post(
        "/api/v1/chatbot/ask",
        json={"message": "otp mail e ashe na ki korbo"},
        headers=API_HEADERS,
    )
    assert otp_res.status_code == 200
    assert otp_res.json()["data"]["matched_code"] == "NL-ACC-007"

    # 5. Admin panel Chatbot KB page renders and shows seeded FAQs
    await admin_login(auth_app)
    kb_page = await auth_app.client.get("/admin/chatbot-faqs")
    assert kb_page.status_code == 200
    assert "Chatbot Knowledge Base" in kb_page.text
    assert "NL-ACC-001" in kb_page.text

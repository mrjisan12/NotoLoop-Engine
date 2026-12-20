from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PROJECT_DIR
from app.models import ChatbotFaq

KNOWLEDGE_BASE_DIR = PROJECT_DIR / "knowledge_base"

PLACEHOLDER_REPLACEMENTS = {
    "[OFFICIAL SUPPORT CHANNEL]": "NotoLoop Support (Contact Support)",
    "[OFFICIAL SUPPORT EMAIL]": "support@notoloop.com",
    "[OFFICIAL SUPPORT URL]": "/contact",
    "[IN-APP SUPPORT LINK]": "Contact Support",
    "[PRIVACY POLICY URL]": "Privacy Policy (/privacy-policy)",
    "[PRIVACY CONTACT / SUPPORT CHANNEL]": "NotoLoop Support (support@notoloop.com)",
    "[REFUND POLICY URL]": "Terms of Service (/terms-of-service)",
    "[REFUND REQUEST CHANNEL]": "NotoLoop Support (/contact)",
    "[PAYMENT SECURITY / PRIVACY POLICY URL]": "Privacy Policy (/privacy-policy)",
    "[POLICY CENTRE URL]": "Terms of Service (/terms-of-service) and Privacy Policy (/privacy-policy)",
    "[COPYRIGHT CONTACT / SUPPORT CHANNEL]": "NotoLoop Support (support@notoloop.com)",
    "[SECURITY SUPPORT CHANNEL]": "NotoLoop Support (/contact)",
    "[PRODUCT FEEDBACK CHANNEL]": "the Suggestion Box or Contact Support (/contact)",
    "[HELP CENTRE URL]": "this Chatbot or Contact Support (/contact)",
    "[AI USAGE / PRICING PAGE]": "the NotoAITutor screen",
    "[RELEVANT ACCOUNT AREA]": "your Account Dashboard (/account/dashboard)",
    "[APPROVED PENDING WINDOW]": "a few minutes (or up to 24 hours)",
    "[CONFIRM IN APP CONFIGURATION]": "PDF, JPG, PNG, or WebP (check the upload form for current limits)",
    "[CONFIRM BEFORE LAUNCH]": "shown directly on the upload and seller terms screen",
}


def _clean_answer(raw: str) -> str:
    text = raw.strip()
    for placeholder, replacement in PLACEHOLDER_REPLACEMENTS.items():
        text = text.replace(placeholder, replacement)
    return text


def _infer_action_and_keywords(code: str, question: str, answer: str) -> tuple[str | None, str | None, str]:
    q_low = (question + " " + answer).lower()
    if "sign up" in q_low or "create an account" in q_low or "register" in q_low:
        return "Sign Up Free", "/signup", "signup,register,account,khulbo,notun"
    if "forgot password" in q_low or "reset" in q_low:
        return "Reset Password", "/forgot-password", "password,forgot,reset,bhule,vule"
    if "otp" in q_low:
        return "Sign Up / Verify", "/signup", "otp,code,verify,mail,ashe na"
    if "withdraw" in q_low or "payout" in q_low or "receive money" in q_low:
        return "Open Withdrawals", "/account/withdraw", "withdraw,payout,taka,tk,bkash,nagad,payment"
    if "upload" in q_low or "sell" in q_low or "rejected" in q_low:
        return "Upload Notes", "/account/my-resources", "upload,sell,bechbo,notes,creator,earnings"
    if "buy" in q_low or "purchase" in q_low or "find notes" in q_low or "marketplace" in q_low:
        return "Browse Marketplace", "/resources", "buy,kinte,notes,search,filter,university,price"
    if "privacy" in q_low:
        return "Privacy Policy", "/privacy-policy", "privacy,data,delete,security"
    if "terms" in q_low or "rules" in q_low or "copyright" in q_low:
        return "Terms of Service", "/terms-of-service", "terms,rules,copyright,policy"
    if "support" in q_low or "contact" in q_low or "feedback" in q_low:
        return "Contact Support", "/contact", "support,contact,help,issue,problem"
    if code.startswith("NL-COM"):
        return "Explore Community", "/community", "group,community,study"
    return None, None, ""


def parse_docx_faqs(docx_path: Path) -> list[dict]:
    """Extract structured FAQ entries from a NotoLoop .docx knowledge base file."""
    with zipfile.ZipFile(docx_path) as zf:
        xml_data = zf.read("word/document.xml")

    tree = ET.fromstring(xml_data)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = []
    for p in tree.findall(".//w:p", ns):
        texts = [t.text for t in p.findall(".//w:t", ns) if t.text]
        joined = "".join(texts).strip()
        if joined:
            paragraphs.append(joined)

    section_re = re.compile(r"^[A-Z]\.\s+(.+)$")
    question_re = re.compile(r"^(NL-[A-Z]+-\d+)\s*\|\s*(.+)$")

    current_category = "General"
    records: list[dict] = []
    i = 0
    order = 0
    while i < len(paragraphs):
        line = paragraphs[i]
        sec_m = section_re.match(line)
        if sec_m:
            current_category = sec_m.group(1).strip()
            i += 1
            continue

        q_m = question_re.match(line)
        if q_m:
            code = q_m.group(1).strip()
            question = q_m.group(2).strip()
            answer_parts: list[str] = []
            j = i + 1
            while j < len(paragraphs):
                nxt = paragraphs[j]
                if question_re.match(nxt) or section_re.match(nxt):
                    break
                if nxt.startswith("NOTOLOOP | AI CHATBOT") or nxt.startswith("Notoloop • FAQ"):
                    j += 1
                    continue
                if nxt.lower().startswith("answer:"):
                    answer_parts.append(nxt[7:].strip())
                else:
                    answer_parts.append(nxt)
                j += 1

            raw_answer = " ".join(p for p in answer_parts if p).strip()
            if raw_answer:
                clean_ans = _clean_answer(raw_answer)
                action_label, action_url, keywords = _infer_action_and_keywords(
                    code, question, clean_ans
                )
                order += 1
                records.append(
                    {
                        "code": code,
                        "category": current_category,
                        "question": question[:500],
                        "answer": clean_ans,
                        "keywords": keywords,
                        "action_label": action_label,
                        "action_url": action_url,
                        "sort_order": order,
                    }
                )
            i = j
            continue
        i += 1

    return records


async def seed_chatbot_faqs(db: AsyncSession, *, overwrite_existing: bool = False) -> int:
    """Idempotently seed ChatbotFaq records from .docx files in knowledge_base/."""
    if not KNOWLEDGE_BASE_DIR.is_dir():
        return 0

    docx_files = sorted(KNOWLEDGE_BASE_DIR.glob("*.docx"))
    if not docx_files:
        return 0

    existing_rows = {
        row.code: row
        for row in (await db.scalars(select(ChatbotFaq).where(ChatbotFaq.code.is_not(None)))).all()
        if row.code
    }

    inserted_or_updated = 0
    for docx_file in docx_files:
        for item in parse_docx_faqs(docx_file):
            code = item["code"]
            existing = existing_rows.get(code)
            if existing is None:
                row = ChatbotFaq(
                    code=code,
                    category=item["category"],
                    question=item["question"],
                    answer=item["answer"],
                    keywords=item["keywords"] or None,
                    action_label=item["action_label"],
                    action_url=item["action_url"],
                    sort_order=item["sort_order"],
                    is_active=True,
                )
                db.add(row)
                existing_rows[code] = row
                inserted_or_updated += 1
            elif overwrite_existing:
                existing.category = item["category"]
                existing.question = item["question"]
                existing.answer = item["answer"]
                existing.keywords = item["keywords"] or None
                existing.action_label = item["action_label"]
                existing.action_url = item["action_url"]
                existing.sort_order = item["sort_order"]
                inserted_or_updated += 1

    await db.flush()
    return inserted_or_updated

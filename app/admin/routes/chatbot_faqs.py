from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import distinct, select

from app.admin.dependencies import AdminDB
from app.admin.forms import form_values, validate_form
from app.admin.services.common import commit, find_or_404, list_page
from app.admin.templating import redirect, render
from app.models import ChatbotFaq
from app.permissions.dependencies import require_permission
from app.services.chatbot import invalidate_chatbot_index
from app.services.chatbot_kb import seed_chatbot_faqs

router = APIRouter(prefix="/chatbot-faqs")


class ChatbotFaqFormInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, max_length=40)
    category: str = Field(min_length=2, max_length=120)
    question: str = Field(min_length=4, max_length=500)
    answer: str = Field(min_length=4)
    keywords: str | None = Field(default=None, max_length=500)
    action_label: str | None = Field(default=None, max_length=80)
    action_url: str | None = Field(default=None, max_length=255)
    sort_order: int = 0
    is_active: bool = True

    @field_validator("code", "category", "question", "answer", "keywords", "action_label", "action_url", mode="before")
    @classmethod
    def strip_text(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value


def _guard(action: str):
    return [Depends(require_permission(f"chatbot_faqs:{action}"))]


async def _form_page(
    request: Request,
    values: dict,
    record: ChatbotFaq | None = None,
    errors: dict | None = None,
    status_code: int = 200,
):
    return render(
        request,
        "chatbot_faq_form.html",
        target=record,
        title=f"{'Edit' if record else 'Create'} FAQ entry",
        active_page="chatbot_faqs",
        values=values,
        errors=errors or {},
        status_code=status_code,
    )


async def _submit(request: Request, db: AdminDB, record: ChatbotFaq | None = None):
    values = await form_values(
        request,
        checkboxes=("is_active",),
        nullable=("code", "keywords", "action_label", "action_url"),
    )
    payload, errors = validate_form(ChatbotFaqFormInput, values)
    if not errors:
        assert payload is not None
        if record is None:
            record = ChatbotFaq(
                code=payload.code,
                category=payload.category,
                question=payload.question,
                answer=payload.answer,
                keywords=payload.keywords,
                action_label=payload.action_label,
                action_url=payload.action_url,
                sort_order=payload.sort_order,
                is_active=payload.is_active,
            )
            db.add(record)
        else:
            record.code = payload.code
            record.category = payload.category
            record.question = payload.question
            record.answer = payload.answer
            record.keywords = payload.keywords
            record.action_label = payload.action_label
            record.action_url = payload.action_url
            record.sort_order = payload.sort_order
            record.is_active = payload.is_active
        await commit(db, "FAQ code already exists or invalid data.")
        invalidate_chatbot_index()
        return redirect(request, "admin_chatbot_faqs", "Chatbot FAQ saved.")

    return await _form_page(request, values, record, errors, 422)


@router.get("", name="admin_chatbot_faqs", dependencies=_guard("read"))
async def index(
    request: Request,
    db: AdminDB,
    q: str = Query(default="", max_length=100),
    category: str = Query(default="", max_length=120),
    page: int = Query(default=1, ge=1),
):
    extra_filters = []
    cleaned_cat = category.strip()
    if cleaned_cat:
        extra_filters.append(ChatbotFaq.category == cleaned_cat)

    rows, total_pages, count = await list_page(
        db,
        ChatbotFaq,
        (ChatbotFaq.code, ChatbotFaq.question, ChatbotFaq.answer, ChatbotFaq.keywords, ChatbotFaq.category),
        q,
        page,
        statement=select(ChatbotFaq).order_by(ChatbotFaq.sort_order.asc(), ChatbotFaq.id.asc()),
        extra_filters=tuple(extra_filters),
    )
    categories = list(
        (
            await db.scalars(
                select(distinct(ChatbotFaq.category)).order_by(ChatbotFaq.category.asc())
            )
        ).all()
    )
    return render(
        request,
        "chatbot_faqs.html",
        rows=rows,
        categories=categories,
        category_filter=cleaned_cat,
        count=count,
        q=q,
        page=page,
        total_pages=total_pages,
        title="Chatbot Knowledge Base",
        active_page="chatbot_faqs",
    )


@router.get("/new", name="admin_chatbot_faqs_create", dependencies=_guard("create"))
async def create_page(request: Request):
    return await _form_page(request, {"is_active": True, "sort_order": 0})


@router.post("/new", name="admin_chatbot_faqs_create_submit", dependencies=_guard("create"))
async def create_submit(request: Request, db: AdminDB):
    return await _submit(request, db)


@router.get("/{record_id}/edit", name="admin_chatbot_faqs_edit", dependencies=_guard("update"))
async def edit_page(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, ChatbotFaq, record_id)
    return await _form_page(
        request,
        {
            "code": record.code or "",
            "category": record.category,
            "question": record.question,
            "answer": record.answer,
            "keywords": record.keywords or "",
            "action_label": record.action_label or "",
            "action_url": record.action_url or "",
            "sort_order": record.sort_order,
            "is_active": record.is_active,
        },
        record,
    )


@router.post("/{record_id}/edit", name="admin_chatbot_faqs_edit_submit", dependencies=_guard("update"))
async def edit_submit(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, ChatbotFaq, record_id)
    return await _submit(request, db, record)


@router.post("/{record_id}/toggle", name="admin_chatbot_faqs_toggle", dependencies=_guard("update"))
async def toggle_active(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, ChatbotFaq, record_id)
    record.is_active = not record.is_active
    await commit(db, "Could not update FAQ status.")
    invalidate_chatbot_index()
    return redirect(
        request,
        "admin_chatbot_faqs",
        f"FAQ {'activated' if record.is_active else 'paused'}.",
    )


@router.post("/{record_id}/delete", name="admin_chatbot_faqs_delete", dependencies=_guard("delete"))
async def delete_record(request: Request, db: AdminDB, record_id: int):
    record = await find_or_404(db, ChatbotFaq, record_id)
    await db.delete(record)
    await commit(db, "Could not delete FAQ entry.")
    invalidate_chatbot_index()
    return redirect(request, "admin_chatbot_faqs", "Chatbot FAQ deleted.")


@router.post("/sync", name="admin_chatbot_faqs_sync", dependencies=_guard("create"))
async def sync_from_docs(request: Request, db: AdminDB):
    count = await seed_chatbot_faqs(db, overwrite_existing=False)
    await commit(db, "Could not sync knowledge base files.")
    invalidate_chatbot_index()
    return redirect(
        request,
        "admin_chatbot_faqs",
        f"Synced knowledge base ({count} new Q&A entries imported).",
    )

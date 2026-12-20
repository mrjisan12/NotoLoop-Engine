from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.dependencies import DBSession
from app.core.responses import response
from app.core.security import auth_rate_limiter
from app.schemas.chatbot import ChatbotAskInput, ChatbotAskRead
from app.schemas.response import ApiResponse
from app.services.chatbot import ask_chatbot

router = APIRouter(
    responses={
        401: {"model": ApiResponse[None], "description": "Invalid or missing API token"},
        422: {"model": ApiResponse[dict], "description": "Request validation failed"},
        429: {"model": ApiResponse[None], "description": "Too many chatbot requests"},
    }
)


@router.post("/ask", response_model=ApiResponse[ChatbotAskRead])
async def chatbot_ask(
    payload: ChatbotAskInput,
    request: Request,
    db: DBSession,
) -> JSONResponse:
    """Answer student questions using NotoLoop's hybrid semantic + BM25 FAQ knowledge base."""
    auth_rate_limiter.check(request, "chatbot-ask")
    data = await ask_chatbot(db, payload.message)
    return response(True, "Chatbot response generated", 200, data)

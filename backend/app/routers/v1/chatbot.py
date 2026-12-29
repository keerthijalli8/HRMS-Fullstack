"""Authenticated chatbot endpoints. No HRMS records are mutated or stored by chat."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import AppError, CurrentUser, authenticate
from app.schemas.chatbot import ChatContext, ChatRequest, ChatResponse, Dashboard
from app.services.chatbot.access import Access, NAMES
from app.services.chatbot.engine import answer_question
from app.services.chatbot.provider import configured_provider

router = APIRouter(prefix="/chatbot", tags=["HRMS Assistant"])


def read_only_transaction(db: Session):
    # The production database is PostgreSQL. Authentication already opened a transaction;
    # PostgreSQL permits changing its access mode to read-only after authentication reads.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SELECT set_config('statement_timeout', :timeout, true)"),
                   {"timeout": str(int(settings.chatbot_request_timeout * 1000))})


@router.get("/context", response_model=ChatContext)
def context(dashboard: Dashboard, user: CurrentUser = Depends(authenticate), db: Session = Depends(get_db)):
    read_only_transaction(db)
    access = Access(db, user, dashboard)
    if not settings.chatbot_enabled:
        return ChatContext(enabled=False, dashboard=dashboard)
    return ChatContext(enabled=True, dashboard=dashboard, welcome=f"Welcome to the {NAMES[dashboard]} HRMS assistant. Ask about your authorized HRMS records or how to use this dashboard.",
                      suggested_questions=access.suggestions(), external_provider_enabled=configured_provider(access) is not None)


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, request: Request, user: CurrentUser = Depends(authenticate), db: Session = Depends(get_db)):
    request.state.skip_live_sync = True
    read_only_transaction(db)
    access = Access(db, user, payload.dashboard)
    if not settings.chatbot_enabled:
        raise AppError(503, "The HRMS assistant is currently disabled.", code="CHATBOT_DISABLED")
    return answer_question(access, payload.message, payload.context_token)

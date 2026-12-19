import json
import re
from datetime import timedelta

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.prompts import system_prompt, user_prompt
from app.ai.provider import AIProviderError, LLMProvider
from app.audit import audit
from app.config import settings
from app.documents.retrieval import Hit, retrieve, scoped_chunks
from app.models import AiUsage, User
from app.schemas import FlashOut, QuizOut
from app.timeutil import utcnow

NOT_FOUND_MESSAGE = "I couldn't find this in your uploaded notes."
CITATION = re.compile(r"\[(\d+)\]")


def check_and_record_usage(db: Session, user: User, kind: str) -> None:
    since = utcnow() - timedelta(hours=24)
    used = db.scalar(
        select(func.count()).select_from(AiUsage).where(AiUsage.user_id == user.id, AiUsage.created_at >= since)
    )
    if used >= settings.ai_daily_limit:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Daily AI request limit reached, try again tomorrow")
    db.add(AiUsage(user_id=user.id, kind=kind))
    audit(db, user.id, "ai_request", kind)
    db.commit()


def _call(llm: LLMProvider, system: str, user: str) -> str:
    try:
        return llm.complete(system, user, settings.ai_max_tokens).strip()
    except AIProviderError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from None


def _citations(hits: list[Hit], answer: str) -> list[dict]:
    referenced = sorted({int(n) for n in CITATION.findall(answer) if 1 <= int(n) <= len(hits)})
    indexes = referenced or list(range(1, len(hits) + 1))
    return [
        {
            "index": i,
            "document_id": hits[i - 1].document.id,
            "document_title": hits[i - 1].document.title,
            "label": hits[i - 1].chunk.label,
            "snippet": hits[i - 1].chunk.text[:280],
        }
        for i in indexes
    ]


def ask(db: Session, user: User, llm: LLMProvider, question: str, document_ids, module_id, task: str = "ask") -> dict:
    hits = retrieve(db, user, question, document_ids, module_id)
    if not hits:
        return {"supported": False, "answer": None, "message": NOT_FOUND_MESSAGE, "citations": []}
    check_and_record_usage(db, user, task)
    answer = _call(llm, system_prompt(task), user_prompt(hits, question))
    if answer.strip().upper().startswith("NOT_IN_NOTES"):
        return {"supported": False, "answer": None, "message": NOT_FOUND_MESSAGE, "citations": []}
    return {"supported": True, "answer": answer, "message": None, "citations": _citations(hits, answer)}


def _document_hits(db: Session, user: User, document_id: int) -> list[Hit]:
    candidates = scoped_chunks(db, user, [document_id])
    hits: list[Hit] = []
    used = 0
    for chunk, document in candidates:
        if used + len(chunk.text) > settings.study_context_chars:
            break
        hits.append(Hit(chunk, document, 0.0))
        used += len(chunk.text)
    return hits


def generate_text(db: Session, user: User, llm: LLMProvider, document_id: int, task: str) -> dict:
    hits = _document_hits(db, user, document_id)
    if not hits:
        raise HTTPException(status.HTTP_409_CONFLICT, "This document has no readable content yet")
    check_and_record_usage(db, user, task)
    text = _call(llm, system_prompt(task), user_prompt(hits))
    return {"document_id": document_id, "text": text}


def _parse_json(raw: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The AI returned an unreadable response, please try again"
        ) from None
    if not isinstance(data, dict):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The AI returned an unreadable response, please try again")
    return data


def generate_structured(db: Session, user: User, llm: LLMProvider, document_id: int, task: str, count: int) -> dict:
    hits = _document_hits(db, user, document_id)
    if not hits:
        raise HTTPException(status.HTTP_409_CONFLICT, "This document has no readable content yet")
    check_and_record_usage(db, user, task)
    raw = _call(llm, system_prompt(task, count), user_prompt(hits))
    data = _parse_json(raw)
    model = QuizOut if task == "quiz" else FlashOut
    try:
        parsed = model.model_validate(data)
    except ValidationError:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The AI returned an invalid structure, please try again"
        ) from None
    items = parsed.questions if task == "quiz" else parsed.cards
    if not items:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The AI could not build anything from these notes")
    return parsed.model_dump()

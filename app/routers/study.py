from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.access import module_for_member
from app.ai import study
from app.ai.provider import AIProviderError, LLMProvider, build_provider
from app.database import get_db
from app.deps import get_current_user
from app.models import Document, User
from app.routers.documents import own_document
from app.schemas import AskIn, AskOut, DocIdIn, ExplainIn, FlashIn, FlashOut, QuizIn, QuizOut, TextOut

router = APIRouter(prefix="/study", tags=["study"])


def get_llm() -> LLMProvider:
    try:
        return build_provider()
    except AIProviderError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from None


def _check_scope(db: Session, user: User, document_ids: list[int] | None, module_id: int | None) -> None:
    for document_id in document_ids or []:
        own_document(db, document_id, user)
    if module_id is not None:
        module_for_member(db, module_id, user)


def _ready_document(db: Session, user: User, document_id: int) -> Document:
    document = own_document(db, document_id, user)
    if document.status != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "This document is not ready yet")
    return document


@router.post("/ask", response_model=AskOut)
def ask(
    payload: AskIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    llm: LLMProvider = Depends(get_llm),
):
    _check_scope(db, user, payload.document_ids, payload.module_id)
    return study.ask(db, user, llm, payload.question, payload.document_ids, payload.module_id)


@router.post("/explain", response_model=AskOut)
def explain(
    payload: ExplainIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    llm: LLMProvider = Depends(get_llm),
):
    _check_scope(db, user, payload.document_ids, payload.module_id)
    return study.ask(db, user, llm, payload.concept, payload.document_ids, payload.module_id, task="explain")


@router.post("/summary", response_model=TextOut)
def summary(
    payload: DocIdIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    llm: LLMProvider = Depends(get_llm),
):
    _ready_document(db, user, payload.document_id)
    return study.generate_text(db, user, llm, payload.document_id, "summary")


@router.post("/revision-notes", response_model=TextOut)
def revision_notes(
    payload: DocIdIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    llm: LLMProvider = Depends(get_llm),
):
    _ready_document(db, user, payload.document_id)
    return study.generate_text(db, user, llm, payload.document_id, "notes")


@router.post("/quiz", response_model=QuizOut)
def quiz(
    payload: QuizIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    llm: LLMProvider = Depends(get_llm),
):
    _ready_document(db, user, payload.document_id)
    return study.generate_structured(db, user, llm, payload.document_id, "quiz", payload.count)


@router.post("/flashcards", response_model=FlashOut)
def flashcards(
    payload: FlashIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    llm: LLMProvider = Depends(get_llm),
):
    _ready_document(db, user, payload.document_id)
    return study.generate_structured(db, user, llm, payload.document_id, "flashcards", payload.count)

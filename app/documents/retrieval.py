import math
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Document, DocumentChunk, User

STOPWORDS = frozenset(
    "a an the of in on at to for from by with without and or but if then so as is are was were be been being "
    "do does did done have has had it its this that these those what which who whom whose why how when where "
    "can could should would will shall may might must not no yes about into over under between among "
    "explain describe define give tell show list state difference compare comparison versus "
    "me my i you your we our they their there here "
    "please also than more most some any each every".split()
)


def tokenise(text: str) -> list[str]:
    tokens = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        tokens.append(word)
    return tokens


def query_terms(question: str) -> list[str]:
    seen: list[str] = []
    for token in tokenise(question):
        if token not in STOPWORDS and token not in seen:
            seen.append(token)
    return seen


@dataclass
class Hit:
    chunk: DocumentChunk
    document: Document
    score: float


def scoped_chunks(
    db: Session, user: User, document_ids: list[int] | None = None, module_id: int | None = None
) -> list[tuple[DocumentChunk, Document]]:
    stmt = (
        select(DocumentChunk, Document)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            Document.owner_id == user.id,
            DocumentChunk.owner_id == user.id,
            Document.status == "ready",
        )
        .order_by(Document.id, DocumentChunk.position)
    )
    if document_ids:
        stmt = stmt.where(Document.id.in_(document_ids))
    if module_id is not None:
        stmt = stmt.where(Document.module_id == module_id)
    return [(chunk, document) for chunk, document in db.execute(stmt)]


def rank(question: str, candidates: list[tuple[DocumentChunk, Document]], top_k: int | None = None) -> list[Hit]:
    terms = query_terms(question)
    if not terms or not candidates:
        return []
    tokenised = [tokenise(chunk.text) for chunk, _ in candidates]
    total = len(candidates)
    average_length = sum(len(t) for t in tokenised) / total or 1.0
    document_frequency = {term: sum(1 for tokens in tokenised if term in tokens) for term in terms}
    hits: list[Hit] = []
    for (chunk, document), tokens in zip(candidates, tokenised, strict=True):
        present = [term for term in terms if term in tokens]
        if len(present) / len(terms) < settings.retrieval_min_coverage:
            continue
        score = 0.0
        for term in present:
            tf = tokens.count(term)
            idf = math.log(1 + (total - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
            score += idf * (tf * 2.5) / (tf + 1.5 * (0.25 + 0.75 * len(tokens) / average_length))
        hits.append(Hit(chunk, document, score))
    hits.sort(key=lambda h: (-h.score, h.document.id, h.chunk.position))
    return hits[: top_k or settings.retrieval_top_k]


def retrieve(
    db: Session,
    user: User,
    question: str,
    document_ids: list[int] | None = None,
    module_id: int | None = None,
) -> list[Hit]:
    return rank(question, scoped_chunks(db, user, document_ids, module_id))

import os
import re
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import settings
from app.documents.chunking import chunk_segments
from app.documents.extract import ExtractionError, extract_segments
from app.models import Document, DocumentChunk
from app.timeutil import utcnow


def clean_filename(name: str) -> str:
    base = os.path.basename(name.replace("\\", "/"))
    base = re.sub(r"[^\w.\- ]", "", base).strip()
    return (base or "upload")[:120]


def storage_path(owner_id: int, stored_name: str) -> Path:
    return Path(settings.upload_dir) / str(owner_id) / stored_name


def write_file(owner_id: int, stored_name: str, data: bytes) -> None:
    path = storage_path(owner_id, stored_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def remove_file(owner_id: int, stored_name: str) -> None:
    storage_path(owner_id, stored_name).unlink(missing_ok=True)


def index_document(db: Session, document: Document, data: bytes) -> None:
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    document.status = "processing"
    document.error = None
    db.flush()
    try:
        segments = extract_segments(document.kind, data)
        chunks = chunk_segments(segments)
    except ExtractionError as error:
        document.status = "failed"
        document.error = str(error)[:300]
        document.chunk_count = 0
        document.updated_at = utcnow()
        return
    for position, (label, text) in enumerate(chunks):
        db.add(
            DocumentChunk(
                document_id=document.id, owner_id=document.owner_id, position=position, label=label, text=text
            )
        )
    document.status = "ready"
    document.chunk_count = len(chunks)
    document.updated_at = utcnow()

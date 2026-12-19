import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.access import module_for_member
from app.audit import audit
from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.documents.extract import UploadRejected, validate_upload
from app.documents.service import clean_filename, index_document, remove_file, storage_path, write_file
from app.models import Document, DocumentChunk, User
from app.notify import notify
from app.schemas import DocumentOut

router = APIRouter(prefix="/documents", tags=["documents"])


def own_document(db: Session, document_id: int, user: User) -> Document:
    document = db.get(Document, document_id)
    if document is None or document.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return document


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=160),
    module_id: int | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The file is too large")
    filename = clean_filename(file.filename or "upload")
    try:
        kind = validate_upload(filename, data)
    except UploadRejected as rejected:
        audit(db, user.id, "upload_rejected", rejected.message)
        db.commit()
        raise HTTPException(rejected.status_code, rejected.message) from None
    if module_id is not None:
        module_for_member(db, module_id, user)
    count = db.scalar(select(func.count()).select_from(Document).where(Document.owner_id == user.id))
    if count >= settings.max_documents_per_user:
        raise HTTPException(status.HTTP_409_CONFLICT, "Document limit reached, delete something first")
    stored_name = f"{uuid.uuid4().hex}.{kind}"
    document = Document(
        owner_id=user.id,
        module_id=module_id,
        title=(title or "").strip() or filename.rsplit(".", 1)[0],
        original_filename=filename,
        kind=kind,
        stored_name=stored_name,
        size_bytes=len(data),
    )
    db.add(document)
    db.flush()
    write_file(user.id, stored_name, data)
    index_document(db, document, data)
    outcome = "ready to study from" if document.status == "ready" else "could not be processed"
    notify(db, user.id, "document", f"Your notes '{document.title}' are {outcome}")
    audit(db, user.id, "document_upload", f"document={document.id} status={document.status}")
    db.commit()
    return document


@router.get("", response_model=list[DocumentOut])
def list_documents(module_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stmt = select(Document).where(Document.owner_id == user.id).order_by(Document.created_at.desc(), Document.id.desc())
    if module_id is not None:
        stmt = stmt.where(Document.module_id == module_id)
    return list(db.scalars(stmt))


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return own_document(db, document_id, user)


@router.post("/{document_id}/reindex", response_model=DocumentOut)
def reindex_document(document_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    document = own_document(db, document_id, user)
    path = storage_path(user.id, document.stored_name)
    if not path.exists():
        raise HTTPException(status.HTTP_410_GONE, "The original file is no longer stored")
    data = path.read_bytes()
    try:
        validate_upload(document.original_filename, data)
    except UploadRejected as rejected:
        raise HTTPException(rejected.status_code, rejected.message) from None
    index_document(db, document, data)
    audit(db, user.id, "document_reindex", f"document={document.id} status={document.status}")
    db.commit()
    return document


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    document = own_document(db, document_id, user)
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    stored_name = document.stored_name
    db.delete(document)
    audit(db, user.id, "document_delete", f"document={document_id}")
    db.commit()
    remove_file(user.id, stored_name)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

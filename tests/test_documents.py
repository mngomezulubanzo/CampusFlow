from pathlib import Path

import pytest
from sqlalchemy import select

from app.config import settings
from app.documents.chunking import MAX_CHARS, OVERLAP_CHARS, chunk_segments
from app.documents.extract import Segment
from app.models import AuditLog, DocumentChunk
from tests.helpers import NOTES, make_docx, make_pdf, make_zip, upload, upload_notes


def test_upload_txt_becomes_ready_with_chunks(client, student, db):
    document = upload_notes(client, student)
    assert document["status"] == "ready"
    assert document["kind"] == "txt"
    assert document["title"] == "java-notes"
    assert document["chunk_count"] >= 1
    assert db.scalar(select(DocumentChunk).where(DocumentChunk.document_id == document["id"])) is not None


def test_upload_pdf_keeps_page_labels(client, student, db):
    data = make_pdf(["Photosynthesis converts light energy into chemical energy.", "Mitochondria produce ATP."])
    response = upload(client, student, "biology.pdf", data)
    assert response.status_code == 201
    assert response.json()["status"] == "ready"
    labels = [c.label for c in db.scalars(select(DocumentChunk).order_by(DocumentChunk.position))]
    assert labels == ["Page 1", "Page 2"]


def test_upload_docx_uses_headings_as_sections(client, student, db):
    data = make_docx(
        [
            ("Inheritance", "A subclass reuses fields and methods of its parent."),
            ("Interfaces", "An interface defines a contract."),
        ]
    )
    response = upload(client, student, "oop.docx", data)
    assert response.status_code == 201
    labels = [c.label for c in db.scalars(select(DocumentChunk).order_by(DocumentChunk.position))]
    assert labels == ["Section: Inheritance", "Section: Interfaces"]


def test_pdf_without_text_is_marked_failed(client, student):
    response = upload(client, student, "scan.pdf", make_pdf([""]))
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert body["chunk_count"] == 0
    assert "No readable text" in body["error"]


@pytest.mark.parametrize(
    "name,data,status",
    [
        ("malware.exe", b"MZ\x90\x00", 415),
        ("notes.pdf", b"this is just text pretending to be a pdf", 400),
        ("notes.docx", b"not a zip at all", 400),
        ("notes.txt", b"binary\x00data", 400),
        ("notes.txt", b"\xff\xfe\xfa invalid utf8 \x80", 400),
        ("empty.txt", b"", 400),
        ("script.pdf", b"%PDF-1.4\n1 0 obj\n<< /Type /Action /S /JavaScript /JS (app.alert(1)) >>\nendobj\n%%EOF", 400),
        ("launch.pdf", b"%PDF-1.4\n1 0 obj\n<< /S /Launch /F (cmd.exe) >>\nendobj\n%%EOF", 400),
        ("macro.docx", make_zip({"word/document.xml": b"<w/>", "word/vbaProject.bin": b"x"}), 400),
        ("embedded.docx", make_zip({"word/document.xml": b"<w/>", "word/embeddings/oleObject1.bin": b"x"}), 400),
        ("bomb.docx", make_zip({"word/document.xml": b"0" * 3_000_000}), 400),
    ],
)
def test_unsafe_or_mismatched_uploads_are_rejected(client, student, db, name, data, status):
    response = upload(client, student, name, data)
    assert response.status_code == status
    assert client.get("/documents", headers=student.headers).json() == []
    assert "upload_rejected" in [row.action for row in db.scalars(select(AuditLog))]


def test_oversized_upload_is_rejected(client, student):
    settings.max_upload_bytes = 1000
    try:
        assert upload(client, student, "big.txt", b"a" * 1001).status_code == 413
        assert upload(client, student, "ok.txt", b"hello world notes " * 10).status_code == 201
    finally:
        settings.max_upload_bytes = 5_000_000


def test_extracted_size_limit_blocks_expanding_docx(client, student):
    settings.max_uncompressed_bytes = 100
    try:
        data = make_docx([("Heading", "Some content for the document body.")])
        assert upload(client, student, "x.docx", data).status_code == 400
    finally:
        settings.max_uncompressed_bytes = 50_000_000


def test_path_traversal_filename_is_neutralised(client, student):
    response = upload(client, student, "../../etc/passwd.txt", b"harmless notes about passwords and hashing")
    assert response.status_code == 201
    assert response.json()["original_filename"] == "passwd.txt"
    root = Path(settings.upload_dir).resolve()
    files = [p for p in root.rglob("*") if p.is_file()]
    assert len(files) == 1
    assert root in files[0].resolve().parents
    assert files[0].name != "passwd.txt"


def test_upload_creates_in_app_notification(client, student):
    upload_notes(client, student)
    messages = [n["message"] for n in client.get("/notifications", headers=student.headers).json()]
    assert any("ready to study from" in m for m in messages)


def test_documents_require_login(client):
    assert client.get("/documents").status_code == 401
    assert client.post("/documents", files={"file": ("a.txt", b"hello there", "text/plain")}).status_code == 401
    assert client.post("/study/ask", json={"question": "anything"}).status_code == 401


def test_users_cannot_access_each_others_documents(client, student, other_student):
    document = upload_notes(client, student)
    url = f"/documents/{document['id']}"
    assert client.get(url, headers=other_student.headers).status_code == 404
    assert client.post(f"{url}/reindex", headers=other_student.headers).status_code == 404
    assert client.delete(url, headers=other_student.headers).status_code == 404
    assert client.get("/documents", headers=other_student.headers).json() == []
    assert client.get(url, headers=student.headers).status_code == 200


def test_module_link_requires_membership(client, lecturer, module, student, other_student):
    client.post(f"/modules/{module['id']}/enrol", headers=student.headers)
    assert upload(client, student, "n.txt", b"notes about arrays and loops", module_id=module["id"]).status_code == 201
    assert (
        upload(client, other_student, "n.txt", b"notes about arrays and loops", module_id=module["id"]).status_code
        == 404
    )
    listed = client.get("/documents", params={"module_id": module["id"]}, headers=student.headers).json()
    assert len(listed) == 1


def test_delete_removes_file_chunks_and_search_results(client, student, db):
    document = upload_notes(client, student)
    assert client.delete(f"/documents/{document['id']}", headers=student.headers).status_code == 204
    assert [p for p in Path(settings.upload_dir).rglob("*") if p.is_file()] == []
    assert db.scalar(select(DocumentChunk)) is None
    asked = client.post("/study/ask", json={"question": "What is polymorphism in Java?"}, headers=student.headers)
    assert asked.json()["supported"] is False


def test_reindex_rebuilds_chunks(client, student, db):
    document = upload_notes(client, student)
    before = document["chunk_count"]
    for chunk in db.scalars(select(DocumentChunk)):
        db.delete(chunk)
    db.commit()
    response = client.post(f"/documents/{document['id']}/reindex", headers=student.headers)
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["chunk_count"] == before
    assert len(list(db.scalars(select(DocumentChunk)))) == before


def test_reindex_fails_cleanly_when_file_missing(client, student):
    document = upload_notes(client, student)
    for path in Path(settings.upload_dir).rglob("*"):
        if path.is_file():
            path.unlink()
    assert client.post(f"/documents/{document['id']}/reindex", headers=student.headers).status_code == 410


def test_chunks_are_bounded_and_overlap():
    text = " ".join(f"Sentence number {i} explains a small idea about topic {i}." for i in range(120))
    chunks = chunk_segments([Segment("Part 1", text)])
    assert len(chunks) > 3
    assert all(len(body) <= MAX_CHARS + OVERLAP_CHARS + 1 for _, body in chunks)
    first_tail = chunks[0][1][-40:]
    assert first_tail.split()[-1] in chunks[1][1]


def test_notes_fixture_is_single_chunk():
    assert len(chunk_segments([Segment("Part 1", NOTES)])) == 1

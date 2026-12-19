import io
import re
import zipfile
from dataclasses import dataclass

from app.config import settings

ALLOWED_KINDS = {".txt": "txt", ".pdf": "pdf", ".docx": "docx"}
PDF_FORBIDDEN = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia)(?![A-Za-z0-9])")
DOCX_FORBIDDEN_PARTS = ("vbaproject", "macros", "/embeddings/", "activex", "/oleobject")


class UploadRejected(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class ExtractionError(Exception):
    pass


@dataclass
class Segment:
    label: str
    text: str


def validate_upload(filename: str, data: bytes) -> str:
    lowered = filename.lower()
    kind = next((k for ext, k in ALLOWED_KINDS.items() if lowered.endswith(ext)), None)
    if kind is None:
        raise UploadRejected(415, "Only PDF, DOCX and TXT files are supported")
    if not data:
        raise UploadRejected(400, "The file is empty")
    if kind == "pdf":
        _validate_pdf(data)
    elif kind == "docx":
        _validate_docx(data)
    else:
        _validate_txt(data)
    return kind


def _validate_pdf(data: bytes) -> None:
    if not data.startswith(b"%PDF-"):
        raise UploadRejected(400, "The file content does not match a PDF")
    if PDF_FORBIDDEN.search(data):
        raise UploadRejected(400, "PDFs with scripts, launch actions or embedded files are not accepted")


def _validate_docx(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04") or not zipfile.is_zipfile(io.BytesIO(data)):
        raise UploadRejected(400, "The file content does not match a DOCX document")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            names = [info.filename.lower() for info in infos]
            if "word/document.xml" not in names:
                raise UploadRejected(400, "The file content does not match a DOCX document")
            if len(infos) > 2000:
                raise UploadRejected(400, "The document contains too many internal files")
            total = sum(info.file_size for info in infos)
            if total > settings.max_uncompressed_bytes:
                raise UploadRejected(400, "The document expands to an unsafe size")
            for info in infos:
                if info.file_size > 1_000_000 and info.compress_size * 100 < info.file_size:
                    raise UploadRejected(400, "The document has a suspicious compression ratio")
            if any(part in name for name in names for part in DOCX_FORBIDDEN_PARTS):
                raise UploadRejected(400, "Documents with macros or embedded objects are not accepted")
    except zipfile.BadZipFile:
        raise UploadRejected(400, "The file content does not match a DOCX document") from None


def _validate_txt(data: bytes) -> None:
    if b"\x00" in data:
        raise UploadRejected(400, "The file is not plain text")
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UploadRejected(400, "Text files must be UTF-8 encoded") from None


def extract_segments(kind: str, data: bytes) -> list[Segment]:
    if kind == "txt":
        segments = [Segment("Part 1", data.decode("utf-8-sig"))]
    elif kind == "pdf":
        segments = _extract_pdf(data)
    elif kind == "docx":
        segments = _extract_docx(data)
    else:
        raise ExtractionError("Unsupported file type")
    segments = [Segment(s.label, s.text.strip()) for s in segments if s.text.strip()]
    if not segments:
        raise ExtractionError("No readable text was found in this file")
    total = 0
    limited = []
    for segment in segments:
        remaining = settings.max_text_chars - total
        if remaining <= 0:
            break
        limited.append(Segment(segment.label, segment.text[:remaining]))
        total += len(limited[-1].text)
    return limited


def _extract_pdf(data: bytes) -> list[Segment]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ExtractionError("Encrypted PDFs are not supported")
        if len(reader.pages) > settings.max_pdf_pages:
            raise ExtractionError(f"PDFs are limited to {settings.max_pdf_pages} pages")
        return [Segment(f"Page {i + 1}", page.extract_text() or "") for i, page in enumerate(reader.pages)]
    except PyPdfError:
        raise ExtractionError("The PDF could not be read") from None


def _extract_docx(data: bytes) -> list[Segment]:
    from docx import Document as DocxDocument

    try:
        document = DocxDocument(io.BytesIO(data))
    except Exception:
        raise ExtractionError("The Word document could not be read") from None
    segments: list[Segment] = []
    label = "Part 1"
    lines: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name or "") if paragraph.style is not None else ""
        if style.startswith("Heading") or style == "Title":
            if lines:
                segments.append(Segment(label, "\n".join(lines)))
                lines = []
            label = f"Section: {text[:60]}"
            continue
        lines.append(text)
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    if lines:
        segments.append(Segment(label, "\n".join(lines)))
    return segments

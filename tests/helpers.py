import io
import zipfile

from docx import Document as DocxDocument
from reportlab.pdfgen import canvas

NOTES = (
    "Polymorphism allows objects of different classes to be treated through a common interface. "
    "In Java, polymorphism is achieved through inheritance and interface implementation.\n\n"
    "Encapsulation hides the internal state of an object and exposes behaviour through methods. "
    "Private fields and public getters are the usual approach.\n\n"
    "A stack stores method calls and local variables, while the heap stores objects created at runtime."
)


def make_pdf(pages: list[str]) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    for text in pages:
        if text:
            pdf.drawString(72, 750, text)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def make_docx(sections: list[tuple[str, str]]) -> bytes:
    document = DocxDocument()
    for heading, body in sections:
        document.add_heading(heading, level=1)
        document.add_paragraph(body)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def upload(client, account, name, data, **form):
    return client.post(
        "/documents",
        files={"file": (name, data, "application/octet-stream")},
        data={k: str(v) for k, v in form.items()},
        headers=account.headers,
    )


def upload_notes(client, account, name="java-notes.txt", text=NOTES, **form):
    response = upload(client, account, name, text.encode(), **form)
    assert response.status_code == 201, response.text
    return response.json()

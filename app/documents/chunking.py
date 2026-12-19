import re

from app.documents.extract import Segment

MAX_CHARS = 900
OVERLAP_CHARS = 120
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _pieces(text: str) -> list[str]:
    pieces: list[str] = []
    for paragraph in re.split(r"\n\s*\n|\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= MAX_CHARS:
            pieces.append(paragraph)
            continue
        for sentence in SENTENCE_SPLIT.split(paragraph):
            while len(sentence) > MAX_CHARS:
                pieces.append(sentence[:MAX_CHARS])
                sentence = sentence[MAX_CHARS:]
            if sentence.strip():
                pieces.append(sentence.strip())
    return pieces


def _tail(text: str) -> str:
    if len(text) <= OVERLAP_CHARS:
        return text
    tail = text[-OVERLAP_CHARS:]
    cut = tail.find(" ")
    return tail[cut + 1 :] if cut != -1 else tail


def chunk_segments(segments: list[Segment]) -> list[tuple[str, str]]:
    chunks: list[tuple[str, str]] = []
    for segment in segments:
        current = ""
        for piece in _pieces(segment.text):
            if current and len(current) + len(piece) + 1 > MAX_CHARS:
                chunks.append((segment.label, current))
                current = _tail(current) + " " + piece
                if len(current) > MAX_CHARS:
                    current = piece
            else:
                current = f"{current} {piece}".strip()
        if current:
            chunks.append((segment.label, current))
    return chunks

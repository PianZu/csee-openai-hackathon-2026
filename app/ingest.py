"""Turn attached files into plain text with numbered segments.

The model cites a segment and a quote; code checks that the quote really is in the
source. Supported: .txt, .eml, .csv, .pdf (other types are read as UTF-8 text).
"""

import base64
import binascii
import csv
import dataclasses
import email
import email.policy
import io
import re

import pypdf


@dataclasses.dataclass(frozen=True)
class Segment:
    """A numbered part of a source text."""

    id: str
    text: str


@dataclasses.dataclass(frozen=True)
class Document:
    """One attached file as segments."""

    name: str
    segments: list[Segment]

    def render(self) -> str:
        body = "\n".join(f"[{segment.id}] {segment.text}" for segment in self.segments)
        return f'<file name="{self.name}">\n{body}\n</file>'


class IngestError(ValueError):
    """A file cannot be read."""


MAX_SEGMENT_CHARS = 1200
HEADING = re.compile(r"\n(?=\d+(?:\.\d+)*\.?\s+[A-Z])")


def _split_long(part: str) -> list[str]:
    """Split a long paragraph at line ends into pieces of at most MAX_SEGMENT_CHARS."""
    if len(part) <= MAX_SEGMENT_CHARS:
        return [part]
    pieces, current = [], ""
    for line in part.split("\n"):
        if current and len(current) + len(line) > MAX_SEGMENT_CHARS:
            pieces.append(current)
            current = ""
        current = f"{current}\n{line}" if current else line
    return pieces + ([current] if current else [])


def _paragraphs(text: str) -> list[str]:
    """Split text at blank lines and before numbered headings ("2. Roles", "4.1 Orders")."""
    text = text.replace("\r\n", "\n").replace("\f", "\n\n")
    parts = []
    for block in re.split(r"\n\s*\n", text):
        for part in HEADING.split(block):
            part = re.sub(r"[ \t]+", " ", part).strip()
            if part:
                parts += _split_long(part)
    return parts


def _eml_text(raw: bytes) -> str:
    message = email.message_from_bytes(raw, policy=email.policy.default)
    headers = [f"{name}: {message[name]}" for name in ("From", "To", "Date", "Subject") if message[name]]
    parts = []
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                parts.append(part.get_content())
    else:
        parts.append(message.get_content())
    return "\n".join(headers) + "\n\n" + "\n\n".join(str(part) for part in parts)


def _pdf_text(raw: bytes) -> str:
    try:
        reader = pypdf.PdfReader(io.BytesIO(raw))
        return "\f".join(page.extract_text() or "" for page in reader.pages)
    except pypdf.errors.PyPdfError as error:
        raise IngestError(f"The PDF cannot be read: {error}") from error


def _csv_segments(text: str, prefix: str) -> list[Segment]:
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    header = rows[0]
    segments = [Segment(f"{prefix}.header", " | ".join(header))]
    for number, row in enumerate(rows[1:], start=1):
        cells = [f"{name}={value}" for name, value in zip(header, row)]
        segments.append(Segment(f"{prefix}.row{number}", "; ".join(cells)))
    return segments


def read_file(name: str, content_base64: str, index: int) -> Document:
    """Decode one attached file into a Document."""
    try:
        raw = base64.b64decode(content_base64, validate=False)
    except (binascii.Error, ValueError) as error:
        raise IngestError(f"File {name} is not valid base64.") from error
    prefix = f"F{index}"
    suffix = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if suffix == "pdf":
        text = _pdf_text(raw)
    elif suffix == "eml":
        text = _eml_text(raw)
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    if suffix == "csv":
        return Document(name, _csv_segments(text, prefix))
    segments = [Segment(f"{prefix}.{number}", paragraph) for number, paragraph in enumerate(_paragraphs(text), 1)]
    return Document(name, segments)


def read_files(files: list[dict]) -> tuple[list[Document], list[str]]:
    """Read all files; return the documents and the names of files that could not be read."""
    documents, failed = [], []
    for index, file in enumerate(files, start=1):
        try:
            documents.append(read_file(str(file.get("name", f"file{index}")), str(file.get("content_base64", "")), index))
        except IngestError:
            failed.append(str(file.get("name", f"file{index}")))
    return documents, failed


def normalize(text: str) -> str:
    """Normalize text for quote matching."""
    text = text.lower().replace("\u2013", "-").replace("\u2014", "-").replace("\u2019", "'")
    return re.sub(r"[^a-z0-9%.,'-]+", " ", text).strip()


def quote_found(quote: str, sources: list[str]) -> bool:
    """Return True if the quote occurs in one of the sources (whitespace and case ignored)."""
    wanted = normalize(quote)
    if not wanted:
        return False
    return any(wanted in normalize(source) for source in sources)

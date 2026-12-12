"""Extract attachment text for the rule interpreter."""

import csv
from email import policy
from email.parser import BytesParser
from io import BytesIO, StringIO
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError


def extract_attachment(name: str, content: bytes) -> dict:
    """Return model text and ordered source segments with format-specific locators."""
    suffix = Path(name).suffix.lower()
    segments = []
    if suffix == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise ValueError(f"Unable to read PDF attachment {name!r}.")
        try:
            pages = [page.extract_text() or "" for page in PdfReader(BytesIO(content)).pages]
            text = "\n".join(pages)
            segments = [
                {"locator": {"page": index}, "text": page}
                for index, page in enumerate(pages, 1) if page.strip()
            ]
        except PyPdfError as exc:
            raise ValueError(f"Unable to read PDF attachment {name!r}.") from exc
    elif suffix == ".eml":
        message = BytesParser(policy=policy.default).parsebytes(content)
        body = message.get_body(preferencelist=("plain",))
        text = body.get_content() if body else ""
    elif suffix in {".txt", ".csv"}:
        text = content.decode("utf-8-sig")
        if suffix == ".csv":
            reader = csv.DictReader(StringIO(text))
            lines = text.splitlines(keepends=True)
            reader.fieldnames  # Read the header before recording row positions.
            while True:
                start = reader.line_num + 1
                row = next(reader, None)
                if row is None:
                    break
                segments.append({
                    "locator": {"row": start},
                    "text": "".join(lines[start - 1:reader.line_num]).strip(),
                    "fields": row,
                })
    else:
        raise ValueError(f"Unsupported attachment format for {name!r}.")

    if not text.strip():
        raise ValueError(f"No readable text in attachment {name!r}.")
    return {"name": name, "text": text, "segments": segments or [{"locator": {}, "text": text}]}

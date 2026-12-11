"""Turn attachments (.txt, .eml, .csv, .pdf) into plain text that the model can read.

Plain code, no model: the same file always gives the same text. Each parser keeps the structure that
matters for rules: the headers and messages of an email thread, the columns of each CSV row, the pages
of a PDF.
"""

import csv
import email
import io
from email import policy
from pathlib import PurePath

from pypdf import PdfReader

# More than any planning document needs; keeps a huge file from filling the model's context.
MAX_CHARACTERS = 60_000
SUPPORTED = (".txt", ".eml", ".csv", ".pdf")


class DocumentError(ValueError):
    """The file cannot be read."""


def decode_text(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")


def read_txt(content: bytes) -> str:
    return decode_text(content)


def read_eml(content: bytes) -> str:
    message = email.message_from_bytes(content, policy=policy.default)
    lines = [f"{header}: {message[header]}" for header in ("From", "To", "Cc", "Date", "Subject") if message[header]]
    bodies, attachments = [], []
    for part in message.walk() if message.is_multipart() else [message]:
        if part.is_multipart():
            continue
        if part.get_content_disposition() == "attachment":
            attachments.append(part.get_filename() or "unnamed")
        elif part.get_content_type() == "text/plain":
            bodies.append(part.get_content())
    if not bodies:  # an HTML-only email: keep the text, drop the tags
        import re
        html = [part.get_content() for part in message.walk() if part.get_content_type() == "text/html"]
        bodies = [re.sub(r"<[^>]+>", " ", text) for text in html]
    lines += ["", *bodies]
    if attachments:
        lines.append(f"[The email has attachments that were not sent: {', '.join(attachments)}]")
    return "\n".join(lines).strip()


def read_csv(content: bytes) -> str:
    text = decode_text(content)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in row)]
    if not rows:
        return "(empty table)"
    header, body = rows[0], rows[1:]
    # One line per row with "column = value", so the model does not have to count commas.
    lines = [f"Table with {len(body)} rows and the columns: {', '.join(header)}"]
    for number, row in enumerate(body, 1):
        cells = [f"{name.strip()} = {value.strip()}" for name, value in zip(header, row)]
        cells += [f"(extra) = {value.strip()}" for value in row[len(header):]]
        lines.append(f"row {number}: " + " | ".join(cells))
    return "\n".join(lines)


def read_pdf(content: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(content))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as error:  # pypdf raises many kinds of errors for broken files
        raise DocumentError(f"the PDF cannot be read: {error}") from error
    if not any(page.strip() for page in pages):
        raise DocumentError("the PDF has no text layer (perhaps a scan)")
    return "\n\n".join(f"--- page {number} of {len(pages)} ---\n{page.strip()}" for number, page in enumerate(pages, 1))


READERS = {".txt": read_txt, ".eml": read_eml, ".csv": read_csv, ".pdf": read_pdf}


def extract_text(name: str, content: bytes) -> str:
    suffix = PurePath(name).suffix.lower()
    reader = READERS.get(suffix)
    if reader is None:
        raise DocumentError(f"the file type '{suffix or name}' is not supported (supported: {', '.join(SUPPORTED)})")
    text = reader(content)
    if len(text) > MAX_CHARACTERS:
        text = text[:MAX_CHARACTERS] + f"\n[... cut after {MAX_CHARACTERS} characters]"
    return text

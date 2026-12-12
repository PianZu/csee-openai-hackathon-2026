"""The fixed outside world of bonus track B: news items and prepared supplier replies.

Format: ``bonus/b_external_signal/README.md``. A news item is a Markdown file (title, an italic
source line, the text). A reply is a plain e-mail (``From:`` and ``Subject:`` headers, the text).
"""

import dataclasses
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / "bonus" / "b_external_signal"


@dataclasses.dataclass(frozen=True)
class News:
    id: str
    title: str
    source: str
    text: str

    def full_text(self) -> str:
        return f"{self.title}\n{self.source}\n\n{self.text}"


@dataclasses.dataclass(frozen=True)
class Reply:
    id: str
    sender: str
    subject: str
    text: str
    raw: str
    supplier_id: int | None


def load_news(folder: str | Path = DEFAULT_DIR / "news") -> list[News]:
    """Read all news items, sorted by file name (the date comes first)."""
    items = []
    for path in sorted(Path(folder).glob("*.md")):
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        title = lines[0].lstrip("#").strip() if lines else path.stem
        rest = lines[1:]
        source = ""
        for index, line in enumerate(rest):
            if line.strip():
                if line.strip().startswith("*") and line.strip().endswith("*"):
                    source = line.strip().strip("*").strip()
                    rest = rest[index + 1 :]
                break
        items.append(News(id=path.stem, title=title, source=source, text="\n".join(rest).strip()))
    return items


def _supplier_of(text: str, suppliers: dict[int, dict]) -> int | None:
    """The supplier named in a reply: full name first, then the first word of the name."""
    lowered = text.lower()
    for supplier_id, supplier in sorted(suppliers.items()):
        if supplier["name"].lower() in lowered:
            return supplier_id
    found = [
        supplier_id
        for supplier_id, supplier in sorted(suppliers.items())
        if re.search(rf"\b{re.escape(supplier['name'].split()[0].lower())}\b", lowered)
    ]
    return found[0] if len(found) == 1 else None


def load_replies(suppliers: dict[int, dict], folder: str | Path = DEFAULT_DIR / "supplier_replies") -> list[Reply]:
    """Read all prepared replies and find the supplier of each one."""
    replies = []
    for path in sorted(Path(folder).glob("*.txt")):
        raw = path.read_text(encoding="utf-8").strip()
        headers, _, body = raw.partition("\n\n")
        fields = {}
        for line in headers.splitlines():
            key, _, value = line.partition(":")
            fields[key.strip().lower()] = value.strip()
        replies.append(
            Reply(
                id=path.stem,
                sender=fields.get("from", ""),
                subject=fields.get("subject", ""),
                text=body.strip(),
                raw=raw,
                supplier_id=_supplier_of(f"{path.stem.replace('_', ' ')}\n{raw}", suppliers),
            )
        )
    return replies


def load_retailers(database_path: str | Path) -> list[dict]:
    """The retailers (customers) and their warehouse; ``dataset.load`` does not read them."""
    connection = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT Id, Name, WarehouseId FROM Retailer ORDER BY Id").fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        connection.close()
    return [{"id": row[0], "name": row[1], "warehouse_id": row[2]} for row in rows]

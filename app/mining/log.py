"""The planner log of bonus track A: past order suggestions and what planners did with them.

Format: ``bonus/a_planner_changes/README.md``. One row is one suggested order line.
"""

import csv
import dataclasses
import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOG = ROOT / "bonus" / "a_planner_changes" / "suggestion_log.csv"
ACTIONS = ("accepted", "changed", "rejected")


@dataclasses.dataclass(frozen=True)
class Row:
    """One suggested order line and the planner's action."""

    id: int
    date: datetime.date
    supplier_id: int
    product_id: int
    warehouse_id: int
    suggested: int
    action: str
    final: int | None
    comment: str

    @property
    def rejected(self) -> bool:
        return self.action == "rejected"

    @property
    def ordered(self) -> bool:
        """True when the planner placed the order (accepted or changed)."""
        return self.final is not None

    @property
    def changed(self) -> bool:
        return self.action == "changed"

    @property
    def ratio(self) -> float | None:
        """Final quantity / suggested quantity, None for a rejected suggestion."""
        if self.final is None or self.suggested <= 0:
            return None
        return self.final / self.suggested


class LogError(ValueError):
    """The log cannot be read."""


def _int(value: str) -> int | None:
    value = (value or "").strip()
    return int(float(value)) if value else None


def parse_row(raw: dict) -> Row:
    """Turn one CSV row into a ``Row``."""
    action = (raw.get("PlannerAction") or "").strip().lower()
    if action not in ACTIONS:
        raise LogError(f"Unknown planner action {action!r} in suggestion {raw.get('SuggestionId')}.")
    final = _int(raw.get("FinalQuantity", ""))
    if action == "rejected":
        final = None
    elif final is None:
        raise LogError(f"Suggestion {raw.get('SuggestionId')} was {action} but has no final quantity.")
    return Row(
        id=_int(raw["SuggestionId"]),
        date=datetime.date.fromisoformat(raw["SuggestedOrderDate"].strip()),
        supplier_id=_int(raw["SupplierId"]),
        product_id=_int(raw["ProductId"]),
        warehouse_id=_int(raw["WarehouseId"]),
        suggested=_int(raw["SuggestedQuantity"]),
        action=action,
        final=final,
        comment=(raw.get("Comment") or "").strip(),
    )


def load(path: str | Path = DEFAULT_LOG) -> list[Row]:
    """Read the log, sorted by suggestion id."""
    with open(path, newline="", encoding="utf-8") as handle:
        rows = [parse_row(raw) for raw in csv.DictReader(handle)]
    return sorted(rows, key=lambda row: row.id)

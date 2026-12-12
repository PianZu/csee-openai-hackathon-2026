"""Planning data in the checker's format, plus the derived values that rules use.

The data comes from ``tests/checker.py`` so that the service and the final test read the
database in exactly the same way. Definitions follow ``docs/spherecast/STARTER_KIT.md``.
"""

import copy
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import checker  # noqa: E402  pylint: disable=wrong-import-position,import-error

DAYS_PER_WEEK = 7


def load(database_path: str) -> dict:
    """Load the planning data in the checker's format."""
    return checker.load_data(database_path)


def apply_changes(data: dict, changes: dict | None) -> dict:
    """Return a copy of the data with the checker-format data changes applied."""
    return checker.apply_changes(data, changes)


def copy_data(data: dict) -> dict:
    """Return a deep copy, so that callers can change metadata without side effects."""
    return copy.deepcopy(data)


def horizon_days(data: dict) -> int:
    """Return the number of days in the planning horizon."""
    return len(data["weeks"]) * DAYS_PER_WEEK


def demand_total(data: dict, product_id: int, warehouse_id: int) -> int:
    """Return the forecast demand of one product in one warehouse over the whole horizon."""
    return sum(data["demand"].get((product_id, warehouse_id, week), 0) for week in data["weeks"])


def units_for_days_min(data: dict, product_id: int, warehouse_id: int, days: float) -> int:
    """Return the fewest units that cover ``days`` of stock (used for minimums and thresholds)."""
    return math.ceil(round(days * demand_total(data, product_id, warehouse_id) / horizon_days(data), 9))


def units_for_days_max(data: dict, product_id: int, warehouse_id: int, days: float) -> int:
    """Return the most units that stay within ``days`` of stock (used for maximums)."""
    return math.floor(round(days * demand_total(data, product_id, warehouse_id) / horizon_days(data), 9))


def lead_times(data: dict, product_id: int) -> list[int]:
    """Return the known lead times of all lanes of one product."""
    return [
        lane["lead_time_weeks"]
        for (_, lane_product_id), lane in data["lanes"].items()
        if lane_product_id == product_id and lane["lead_time_weeks"] is not None
    ]


def first_arrival_week(data: dict, product_id: int) -> int | None:
    """Return the first week in which a new order of the product can arrive, or None."""
    times = lead_times(data, product_id)
    if not times:
        return None
    week = data["weeks"][0] + min(times)
    return week if week <= data["weeks"][-1] else None


def line_exists(data: dict, supplier_id: int, product_id: int, week: int) -> bool:
    """Return True if an order line of this lane can be placed in this week."""
    lane = data["lanes"].get((supplier_id, product_id))
    if lane is None or lane["lead_time_weeks"] is None:
        return False
    return week in data["weeks"] and week + lane["lead_time_weeks"] <= data["weeks"][-1]


def price_in_week(lane: dict, week: int) -> float:
    """Return the price of a lane for an order placed in ``week``."""
    return checker.price_in_week(lane, week)


def capacity_in_week(warehouse: dict, week: int) -> int:
    """Return the capacity of a warehouse in ``week``."""
    return checker.capacity_in_week(warehouse, week)

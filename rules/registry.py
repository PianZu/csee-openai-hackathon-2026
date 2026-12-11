"""Rule kinds and how they become solver constraints.

A rule is plain data (a dict). Each kind has a validator and an apply function that
were written ahead of time. The AI only fills in rule data; it never writes code.

Rule format:
    {
      "id": "R1",
      "kind": "safety_stock_days",
      "product_ids": [7, 8],
      "warehouse_ids": [1, 2],
      "parameters": {"days": 30},
      "source_text": "Keep 30 days of safety stock for all drinks."
    }
"""

import math
from dataclasses import dataclass
from typing import Callable

# Days in the 13-week planning horizon: "N days of stock" means S * 91 >= N * total forecast.
HORIZON_DAYS = 91


class RuleError(ValueError):
    """The rule data is incomplete or does not fit the data."""


@dataclass(frozen=True)
class RuleKind:
    description: str
    validate: Callable[[dict, object], None]
    apply: Callable[[object, object, dict], None]
    describe: Callable[[dict, object], str]


def first_arrival_week(data, product_id: int) -> int | None:
    """The first week in which a new order of the product can arrive (1 + shortest lead time)."""
    lead_times = [lane["lead_time_weeks"] for (_, p), lane in data.lanes.items() if p == product_id]
    return 1 + min(lead_times) if lead_times else None


def _validate_scope(rule: dict, data) -> None:
    product_ids, warehouse_ids = rule.get("product_ids"), rule.get("warehouse_ids")
    if not product_ids:
        raise RuleError("the rule names no product")
    if not warehouse_ids:
        raise RuleError("the rule names no warehouse")
    unknown = [p for p in product_ids if p not in data.products]
    if unknown:
        raise RuleError(f"unknown product ids {unknown}")
    unknown = [w for w in warehouse_ids if w not in data.warehouses]
    if unknown:
        raise RuleError(f"unknown warehouse ids {unknown}")


# --- safety_stock_days -------------------------------------------------------------------------


def safety_stock_targets(rule: dict, data) -> dict[tuple[int, int], tuple[int, int]]:
    """(product, warehouse) -> (first week, minimum end stock in units)."""
    days = rule["parameters"]["days"]
    targets = {}
    for product_id in rule["product_ids"]:
        start = first_arrival_week(data, product_id)
        for warehouse_id in rule["warehouse_ids"]:
            total_forecast = sum(data.demand[product_id, warehouse_id, week] for week in data.weeks)
            targets[product_id, warehouse_id] = (start, math.ceil(days * total_forecast / HORIZON_DAYS))
    return targets


def _validate_safety_stock(rule: dict, data) -> None:
    _validate_scope(rule, data)
    days = rule.get("parameters", {}).get("days")
    if not isinstance(days, int) or isinstance(days, bool) or days <= 0:
        raise RuleError(f"days must be a positive whole number, got {days!r}")
    no_supplier = [data.products[p]["name"] for p in rule["product_ids"] if first_arrival_week(data, p) is None]
    if no_supplier:
        raise RuleError(f"no supplier with a known lead time for {', '.join(no_supplier)}")


def _apply_safety_stock(model, data, rule: dict) -> None:
    for (product_id, warehouse_id), (start, units) in safety_stock_targets(rule, data).items():
        for week in data.weeks:
            if week >= start:
                model.cp_model.add(model.end_stock[product_id, warehouse_id, week] >= units)


def _describe_safety_stock(rule: dict, data) -> str:
    days = rule["parameters"]["days"]
    warehouses = ", ".join(data.warehouses[w]["name"] for w in rule["warehouse_ids"])
    lines = [f"At least {days} days of stock at the end of each week, in {warehouses}, "
             "from the first week a new order can arrive:"]
    for product_id in rule["product_ids"]:
        targets = safety_stock_targets({**rule, "product_ids": [product_id]}, data)
        start = next(iter(targets.values()))[0]
        units = ", ".join(f"{data.warehouses[w]['name']} ≥ {u:,}" for (_, w), (_, u) in targets.items())
        lines.append(f"- {data.products[product_id]['name']} (from week {start}): {units} units")
    return "\n".join(lines)


# --- registry ------------------------------------------------------------------------------------

REGISTRY: dict[str, RuleKind] = {
    "safety_stock_days": RuleKind(
        description="Minimum stock, expressed in days of average forecast demand, at the end of each week.",
        validate=_validate_safety_stock,
        apply=_apply_safety_stock,
        describe=_describe_safety_stock,
    ),
}


def validate(rule: dict, data) -> None:
    kind = REGISTRY.get(rule.get("kind"))
    if kind is None:
        raise RuleError(f"unknown rule kind {rule.get('kind')!r}")
    kind.validate(rule, data)


def apply_all(model, data, rules: list[dict]) -> None:
    for rule in rules:
        REGISTRY[rule["kind"]].apply(model, data, rule)


def describe(rule: dict, data) -> str:
    return REGISTRY[rule["kind"]].describe(rule, data)

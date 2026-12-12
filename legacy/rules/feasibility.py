"""Fast checks before solving: rules that contradict each other, and minimums that cannot fit.

They need no solver, so a conflict or an impossible rule gets an exact answer with numbers in a second:
- a minimum and a maximum on the same stock where the minimum is higher (end stock is never above the
  stock at the start of the week, so a minimum on end stock also clashes with a maximum on start stock),
- minimum end stocks that together exceed a warehouse's capacity.
"""

from dataclasses import dataclass

from planner import capacity_in_week
from rules import registry


@dataclass
class Finding:
    rule_ids: list[str]     # the rules that cannot hold together
    text: str               # for the planner, with numbers


def _bounds(rules: list[dict], data):
    """Per (product, warehouse, week): the highest minimum and the lowest maximum, with their rules."""
    minimum, maximum = {}, {}
    for rule in rules:
        if rule["type"] != "stock_bound":
            continue
        for cell, units in registry.stock_cells(rule, data).items():
            if rule["params"]["bound"] == "min" and rule["params"]["position"] == "end":
                if units > minimum.get(cell, (-1, None))[0]:
                    minimum[cell] = (units, rule)
            elif rule["params"]["bound"] == "max":
                if units < maximum.get(cell, (float("inf"), None))[0]:
                    maximum[cell] = (units, rule)
    return minimum, maximum


def check(rules: list[dict], data) -> list[Finding]:
    """`data` must already contain the data changes of `rules`."""
    findings, seen = [], set()
    minimum, maximum = _bounds(rules, data)
    for cell, (low, low_rule) in sorted(minimum.items()):
        high, high_rule = maximum.get(cell, (None, None))
        if high is None or low <= high:
            continue
        pair = (low_rule["id"], high_rule["id"])
        if pair in seen:
            continue
        seen.add(pair)
        product, warehouse, week = cell
        findings.append(Finding(list(pair), (
            f"{low_rule['id']} ({low_rule['description']}) needs at least {low:,} units of "
            f"{data.products[product]['name']} in {data.warehouses[warehouse]['name']} in week {week}, "
            f"but {high_rule['id']} ({high_rule['description']}) allows at most {high:,}."
        )))
    for warehouse_id, warehouse in data.warehouses.items():
        for week in data.weeks:
            cells = {p: minimum[p, warehouse_id, week] for p in data.products if (p, warehouse_id, week) in minimum}
            needed = sum(units for units, _ in cells.values())
            capacity = capacity_in_week(warehouse, week)
            if needed > capacity:
                ids = sorted({rule["id"] for _, rule in cells.values()})
                findings.append(Finding(ids, (
                    f"The minimum stocks of {', '.join(ids)} add up to {needed:,} units in "
                    f"{warehouse['name']} at the end of week {week}, but the warehouse holds at most {capacity:,}."
                )))
                break  # one week per warehouse is enough to show it
    return findings

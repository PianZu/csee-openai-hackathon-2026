"""Template explanations built from facts that code computes (no model prose).

Every number in an explanation comes from the checker or from a comparison of two plans,
so the text cannot invent results.
"""

from app.rules import schema

COST_LABELS = {
    "purchase": "purchase",
    "order": "order costs",
    "storage": "storage",
    "shortage": "lost sales",
    "remaining_stock_value": "value of the stock left at the end",
    "penalties": "penalties",
}


def euros(value: float) -> str:
    return f"{value:,.0f} euros"


def _signed(value: float) -> str:
    return f"{'+' if value >= 0 else '-'}{abs(value):,.0f} euros"


def rule_text(rule_id: str, rule: schema.Rule, description: str) -> str:
    """One line that names a rule and its values."""
    values = {key: value for key, value in rule.params.model_dump().items() if value not in (None, [])}
    value_text = ", ".join(_value_text(key, value) for key, value in values.items())
    text = f"{rule_id}: {description or rule.description}"
    return f"{text} ({rule.kind}{'; ' + value_text if value_text else ''})"


def _value_text(key: str, value: object) -> str:
    if isinstance(value, float):
        return f"{key} {value:g}"
    if isinstance(value, list):
        return f"per {' and '.join(map(str, value))}" if key == "each" else f"{key} {', '.join(map(str, value))}"
    return f"{key} {value}"


def _line_key(order: dict) -> tuple[int, int, int, int]:
    return order["SupplierId"], order["ProductId"], order["WarehouseId"], order["OrderWeek"]


def plan_changes(
    data: dict,
    old_orders: list[dict],
    new_orders: list[dict],
    products: set[int] | None = None,
    limit: int = 12,
) -> tuple[list[str], int]:
    """Describe the changed order lines per product and warehouse; only ``products`` if given.

    Returns the lines and the number of changed product/warehouse pairs.
    """
    old = {_line_key(order): order["Quantity"] for order in old_orders}
    new = {_line_key(order): order["Quantity"] for order in new_orders}
    groups: dict[tuple[int, int], list[tuple[int, str]]] = {}
    for key in set(old) | set(new):
        before, after = old.get(key, 0), new.get(key, 0)
        supplier_id, product_id, warehouse_id, week = key
        if before == after or (products is not None and product_id not in products):
            continue
        supplier = data["suppliers"][supplier_id]["name"]
        if before == 0:
            change = f"week {week}: new order of {after} units from {supplier}"
        elif after == 0:
            change = f"week {week}: order of {before} units from {supplier} removed"
        else:
            change = f"week {week}: {supplier} {before} -> {after} units"
        groups.setdefault((product_id, warehouse_id), []).append((week, change))
    lines = []
    for (product_id, warehouse_id), changes in sorted(groups.items()):
        product = data["products"][product_id]["name"]
        warehouse = data["warehouses"][warehouse_id]["name"]
        lines.append(f"- {product} in {warehouse}: " + "; ".join(text for _, text in sorted(changes)))
    if len(lines) > limit:
        lines = lines[:limit] + [f"- ... and {len(lines) - limit} more product/warehouse pairs."]
    return lines, len(groups)


def cost_change(old_check: dict | None, new_check: dict) -> list[str]:
    """Describe the total cost and the changed cost parts."""
    new_total = new_check["cost"]
    if old_check is None:
        return [f"The plan costs {euros(new_total)}."]
    old_total = old_check["cost"]
    lines = [f"Total cost: {euros(old_total)} -> {euros(new_total)} ({_signed(new_total - old_total)})."]
    parts = []
    for key, label in COST_LABELS.items():
        delta = new_check["cost_parts"].get(key, 0.0) - old_check["cost_parts"].get(key, 0.0)
        if abs(delta) >= 1:
            parts.append(f"{label} {_signed(delta)}")
    if parts:
        lines.append("Cost parts: " + ", ".join(parts) + ".")
    lost_before, lost_after = old_check["lost_sales_units"], new_check["lost_sales_units"]
    if lost_before != lost_after:
        lines.append(f"Lost sales: {lost_before:,} -> {lost_after:,} units.")
    return lines


def explanation(
    data: dict,
    added: list[tuple[str, schema.Rule, str]],
    removed: list[tuple[str, schema.Rule, str]],
    notes: list[str],
    old_orders: list[dict],
    new_orders: list[dict],
    old_check: dict | None,
    new_check: dict,
    scope_products: set[int] | None = None,
) -> str:
    """The full explanation of an approved change. ``scope_products``: products the rules cover (None = all)."""
    parts = []
    if added:
        parts.append("New rules:\n" + "\n".join(f"- {rule_text(*entry)}" for entry in added))
    if removed:
        parts.append("Removed rules:\n" + "\n".join(f"- {rule_text(*entry)}" for entry in removed))
    if notes:
        parts.append("Notes:\n" + "\n".join(f"- {note}" for note in notes))
    parts.append("\n".join(cost_change(old_check, new_check)))
    in_scope, count = plan_changes(data, old_orders, new_orders, scope_products)
    if in_scope:
        parts.append(f"Changed orders of the products that the rules cover ({count} product/warehouse pairs):\n" + "\n".join(in_scope))
    others, other_count = plan_changes(data, old_orders, new_orders, None if scope_products is None else (
        set(data["products"]) - scope_products), limit=6)
    if scope_products is not None and others:
        parts.append(
            f"Other orders that the solver re-balanced to keep the total cost low ({other_count} pairs):\n"
            + "\n".join(others)
        )
    if not in_scope and not (scope_products is not None and others):
        parts.append("The plan did not change: the current plan already obeys the new rules.")
    parts.append(
        f"All {len(new_check['rules'])} active rules with checks are obeyed; the plan has "
        f"{len(new_orders)} order lines."
    )
    return "\n\n".join(parts)

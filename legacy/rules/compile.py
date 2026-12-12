"""From the model's rule spec to a stored rule: resolve the scope, keep the params of the type, validate,
and check the data values the rule depends on.

Spec (what the model fills in; see legacy/agent/graph.py for the schema):
    {"type", "description", "source", "products": {...}, "suppliers": {...}, "warehouses": [ids],
     "weeks": {...}, "params": {...}}
Raises NeedsAnswer (question / data_gap / decline) instead of guessing.
"""

from rules import registry
from rules.data_quality import Issue, scan
from rules.scope import (NeedsAnswer, resolve_products, resolve_suppliers, resolve_warehouses, resolve_weeks)

# The params each type reads; the model's other fields are dropped.
PARAMS = {
    "stock_bound": ("position", "bound", "unit", "value"),
    "line_limit": ("max_units", "multiple", "min_units", "unless_below"),
    "total_limit": ("measure", "op", "value", "penalty_per_unit"),
    "order_minimum": ("min_units",),
    "stock_value_limit": ("max_value",),
    "lost_sales_limit": ("max_units", "max_share_percent"),
    "data_change": ("field", "mode", "value", "text", "price", "lead_time_weeks", "min_order_quantity"),
}
INTEGER_PARAMS = {"max_units", "multiple", "min_units", "lead_time_weeks", "min_order_quantity"}


def _clean(value):
    """Whole numbers as int (the model may send 600.0)."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _params(spec: dict) -> dict:
    raw = spec.get("params") or {}
    params = {}
    for name in PARAMS.get(spec.get("type"), ()):
        value = raw.get(name)
        if name == "unless_below":
            unit, threshold = raw.get("unless_below_unit"), raw.get("unless_below_value")
            value = {"unit": unit, "value": _clean(threshold)} if unit and threshold is not None else None
        elif name in INTEGER_PARAMS and isinstance(value, float):
            value = round(value)
        if value is not None or name in ("unless_below", "penalty_per_unit"):
            params[name] = _clean(value)
    return params


def _named(spec: dict) -> tuple[set[int], set[int]]:
    """Suppliers and products the planner named one by one (not through a category or 'all')."""
    products = set((spec.get("products") or {}).get("ids") or [])
    suppliers = set((spec.get("suppliers") or {}).get("ids") or [])
    return suppliers, products


def _blocking_issue(rule: dict, spec: dict, data, issues: list[Issue]) -> Issue | None:
    """An issue in a value that this rule needs, for a supplier or product the planner named."""
    suppliers, products = _named(spec)
    uses_price = (rule["type"] == "total_limit" and rule["params"]["measure"] == "spend") \
        or rule["type"] == "stock_value_limit" or (rule["type"] == "data_change" and rule["params"]["field"] == "price")
    for issue in issues:
        if issue.entity != "lane":
            continue
        supplier_id, product_id = issue.key
        named = supplier_id in suppliers or product_id in products
        if issue.field == "price" and uses_price and named:
            return issue
        if issue.field == "lead_time" and supplier_id in suppliers and product_id in products \
                and not (rule["type"] == "data_change" and rule["params"]["field"] in ("lead_time", "new_lane")):
            return issue
    return None


def compile_rule(spec: dict, data, message: str, issues: list[Issue] | None = None) -> dict:
    rule_type = spec.get("type")
    if rule_type not in registry.REGISTRY:
        raise NeedsAnswer("decline", f"I cannot represent this rule: the rule type {rule_type!r} is not supported.")
    rule = {
        "type": rule_type,
        "description": (spec.get("description") or "").strip().rstrip("."),
        "scope": {
            "products": resolve_products(spec.get("products"), data),
            "suppliers": resolve_suppliers(spec.get("suppliers"), data),
            "warehouses": resolve_warehouses(spec.get("warehouses"), data),
            "weeks": resolve_weeks(spec.get("weeks"), data),
        },
        "intent": {k: spec.get(k) for k in ("products", "suppliers", "warehouses", "weeks") if spec.get(k)},
        "params": _params(spec),
        "source": spec.get("source") or "message",
        "source_text": message,
    }
    try:
        registry.validate(rule, data)
    except registry.RuleError as error:
        raise NeedsAnswer("question", f"I cannot apply the rule '{rule['description']}': {error}. Can you clarify it?")
    issue = _blocking_issue(rule, spec, data, issues if issues is not None else scan(data))
    if issue:
        raise NeedsAnswer("data_gap", f"The rule '{rule['description']}' depends on a value that looks wrong or is "
                                      f"missing in the data: {issue.text}. What is the correct value?")
    return rule


def data_notes(rule: dict, data, issues: list[Issue]) -> list[str]:
    """Non-blocking issues inside the rule's scope, mentioned in the proposal so nothing is hidden."""
    scope = rule.get("scope") or {}
    products, suppliers = scope.get("products"), scope.get("suppliers")
    notes = []
    for issue in issues:
        if issue.entity == "lane":
            supplier_id, product_id = issue.key
            if (products is None or product_id in products) and (suppliers is None or supplier_id in suppliers):
                if issue.field == "price" and (rule["type"] in ("total_limit", "stock_value_limit")):
                    notes.append(f"Data note: {issue.text}. The plan avoids this offer, but please check it.")
                elif issue.field == "lead_time" and rule["type"] in ("stock_bound", "line_limit", "total_limit"):
                    notes.append(f"Data note: {issue.text}, so the plan cannot order this product from this supplier.")
    return notes

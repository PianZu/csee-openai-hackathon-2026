"""Read-only views for the planner UI (app/web): what a plan does and what a proposal changes.

Nothing here changes the state, the rules or a plan. The final test never calls these views; they only make
visible what the service already decided: the stock, lost sales and cost of a plan by part, the difference
between the live plan and a proposal, and each rule as the data it is stored as.
"""

import sys
from pathlib import Path

LEGACY = Path(__file__).resolve().parent
ROOT = LEGACY.parent
# legacy/ comes first: its top-level `rules` package must win over planner/rules.py.
sys.path[:0] = [str(LEGACY), str(ROOT), str(ROOT / "planner")]
import planner  # noqa: E402
from rules import registry  # noqa: E402


def simulate(data, orders: list[dict]) -> dict:
    """Stock, lost sales and cost of a plan, the same way the planning model counts them.

    data must already contain the changes that rules make to the data (registry.apply_data_changes).
    """
    arrivals: dict[tuple[int, int, int], int] = {}
    purchase, placed = 0.0, set()
    for line in orders:
        lane = data.lanes.get((line["SupplierId"], line["ProductId"]))
        if lane is None:
            continue
        week = line["OrderWeek"] + lane["lead_time_weeks"]
        key = (line["ProductId"], line["WarehouseId"], week)
        arrivals[key] = arrivals.get(key, 0) + line["Quantity"]
        purchase += planner.price_in_week(lane, line["OrderWeek"]) * line["Quantity"]
        placed.add((line["SupplierId"], line["WarehouseId"], line["OrderWeek"]))
    ordering = sum(data.suppliers[s]["order_cost"] for s, _, _ in placed)

    last_week = data.weeks[-1]
    storage = shortage = residual = 0.0
    end_stock: dict[tuple[int, int, int], int] = {}
    lost: dict[tuple[int, int, int], int] = {}
    for product_id, product in data.products.items():
        for warehouse_id in data.warehouses:
            stock = data.stock.get((product_id, warehouse_id), 0)
            for week in data.weeks:
                key = (product_id, warehouse_id, week)
                start = stock + data.open_arrivals.get(key, 0) + arrivals.get(key, 0)
                demand = data.demand.get(key, 0)
                lost[key] = max(0, demand - start)
                stock = start - demand + lost[key]
                end_stock[key] = stock
                storage += product["storage_cost"] * stock
                shortage += product["shortage_cost"] * lost[key]
            residual -= planner.REMAINING_STOCK_VALUE * data.lowest_price.get(product_id, 0) * stock
    parts = {"purchase": purchase, "ordering": ordering, "storage": storage, "lost_sales": shortage,
             "remaining_stock": residual}
    return {"end_stock": end_stock, "lost": lost, "parts": parts, "total": sum(parts.values()),
            "lost_units": sum(lost.values())}


def _line_key(line: dict) -> tuple:
    return line["SupplierId"], line["ProductId"], line["WarehouseId"], line["OrderWeek"]


def _units(orders: list[dict]) -> dict[int, int]:
    totals: dict[int, int] = {}
    for line in orders:
        totals[line["ProductId"]] = totals.get(line["ProductId"], 0) + line["Quantity"]
    return totals


def plan_summary(data, plan: dict, solver_cost: float | None) -> dict:
    sim = simulate(data, plan["orders"])
    summary = {
        "cost": solver_cost if solver_cost is not None else sim["total"],
        "order_lines": len(plan["orders"]),
        "suppliers_used": len({o["SupplierId"] for o in plan["orders"]}),
        "lost_units": sim["lost_units"],
        "parts": {k: round(v, 2) for k, v in sim["parts"].items()},
    }
    # Soft rules (a penalty per unit above a limit) add cost that the stock simulation does not see.
    if solver_cost is not None:
        summary["parts"]["rule_penalties"] = round(max(0.0, solver_cost - sim["total"]), 2)
    return summary


def compare(data, old_orders: list[dict], new_orders: list[dict], old_cost: float, new_cost: float,
            products_in_scope: set[int]) -> dict:
    """The difference between two plans: lines, units per product, stock by week, lost sales, cost by part."""
    old_sim, new_sim = simulate(data, old_orders), simulate(data, new_orders)
    old_lines = {_line_key(o): o["Quantity"] for o in old_orders}
    new_lines = {_line_key(o): o["Quantity"] for o in new_orders}
    keys = set(old_lines) | set(new_lines)
    old_units, new_units = _units(old_orders), _units(new_orders)

    products = []
    for product_id in sorted(set(old_units) | set(new_units) | products_in_scope):
        before, after = old_units.get(product_id, 0), new_units.get(product_id, 0)
        lost_before = sum(v for (p, _, _), v in old_sim["lost"].items() if p == product_id)
        lost_after = sum(v for (p, _, _), v in new_sim["lost"].items() if p == product_id)
        if before == after and lost_before == lost_after and product_id not in products_in_scope:
            continue
        product = data.products[product_id]
        products.append({"id": product_id, "name": product["name"], "category": product["category"],
                         "before": before, "after": after, "in_scope": product_id in products_in_scope,
                         "lost_before": lost_before, "lost_after": lost_after})
    products.sort(key=lambda p: (-abs(p["after"] - p["before"]), not p["in_scope"], p["name"]))

    focus = products_in_scope or {p["id"] for p in products}
    stock_by_week = [
        {"week": week,
         "before": sum(v for (p, _, w), v in old_sim["end_stock"].items() if w == week and p in focus),
         "after": sum(v for (p, _, w), v in new_sim["end_stock"].items() if w == week and p in focus)}
        for week in data.weeks
    ]
    old_parts = {**old_sim["parts"], "rule_penalties": max(0.0, old_cost - old_sim["total"])}
    new_parts = {**new_sim["parts"], "rule_penalties": max(0.0, new_cost - new_sim["total"])}
    return {
        "cost_before": old_cost, "cost_after": new_cost, "cost_delta": new_cost - old_cost,
        "lines": {"added": sum(1 for k in keys if k not in old_lines),
                  "removed": sum(1 for k in keys if k not in new_lines),
                  "changed": sum(1 for k in keys if k in old_lines and k in new_lines and old_lines[k] != new_lines[k]),
                  "before": len(old_lines), "after": len(new_lines)},
        "lost_before": old_sim["lost_units"], "lost_after": new_sim["lost_units"],
        "parts": [{"name": name, "before": round(old_parts[name], 2), "after": round(new_parts[name], 2)}
                  for name in old_parts],
        "products": products[:12],
        "products_total": len(products),
        "focus_products": len(focus),
        "stock_by_week": stock_by_week,
    }


def _names(ids, table: dict) -> list[str] | None:
    return None if ids is None else [table[i]["name"] for i in ids if i in table]


def rule_view(rule: dict, data) -> dict:
    """A rule as the UI shows it: its stored data plus the names behind the resolved ids."""
    scope = rule.get("scope") or {}
    try:
        text = registry.describe(rule, data)
    except Exception:  # a description must never break the view
        text = rule.get("description", "")
    return {
        "id": rule.get("id"),
        "type": rule.get("type"),
        "description": rule.get("description", ""),
        "text": text,
        "source": rule.get("source", "message"),
        "source_text": rule.get("source_text", ""),
        "scope": {
            "products": _names(scope.get("products"), data.products),
            "suppliers": _names(scope.get("suppliers"), data.suppliers),
            "warehouses": _names(scope.get("warehouses"), data.warehouses),
            "weeks": scope.get("weeks"),
        },
        "params": rule.get("params") or {},
        "data": rule,
    }


def workspace(data) -> dict:
    return {
        "products": len(data.products),
        "suppliers": len(data.suppliers),
        "warehouses": [w["name"] for w in data.warehouses.values()],
        "weeks": len(data.weeks),
        "planning_start": data.planning_start.isoformat(),
        "categories": sorted({p["category"] for p in data.products.values()}),
        # id -> name, so the UI can show what the agent's ids mean
        "names": {"products": {i: p["name"] for i, p in data.products.items()},
                  "suppliers": {i: s["name"] for i, s in data.suppliers.items()},
                  "warehouses": {i: w["name"] for i, w in data.warehouses.items()}},
    }

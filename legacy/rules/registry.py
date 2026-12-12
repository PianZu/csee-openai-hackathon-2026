"""General rule types and how they become solver constraints.

A rule is plain data. Every rule has the same shape: a type, a scope of resolved ids and parameters.
The code for each type is written once; any rule is a combination of these parts, so the AI never
writes code for a rule.

    {
      "id": "R1",
      "type": "stock_bound",
      "description": "Each drink has at least 30 days of stock at the end of each week.",
      "scope": {"products": [7, 8, 9, 10, 11, 12], "suppliers": null, "warehouses": null, "weeks": null},
      "intent": {...},              # the scope as the planner said it (category Drinks, ...)
      "params": {"position": "end", "bound": "min", "unit": "days", "value": 30},
      "source": "message", "source_text": "Keep 30 days of safety stock for all drinks."
    }

In a scope, null means "all". Types and their params:

    stock_bound        position: end | start | start_on_arrival, bound: min | max, unit: units | days, value
                       Stock of each product in each warehouse and week. "days" are days of average forecast
                       demand (S * 91 >= days * 13-week forecast); minimums round up, maximums down.
                       Applies from the first week in which a new order of the product can arrive.
    line_limit         max_units, multiple, min_units (any of them), unless_below: {unit, value} or null
                       Each order line (supplier, product, warehouse, order week). max_units 0 blocks ordering.
                       unless_below lifts max_units when the stock at the start of the order week is below it.
    total_limit        measure: quantity | spend | orders, op: <= | >=, value, penalty_per_unit or null
                       The total over all order lines in scope. With a penalty the limit is soft: each unit
                       (euro, order) beyond it adds the penalty to the cost. value 0 + penalty = an extra cost.
    order_minimum      min_units: each order (supplier, warehouse, week) in scope has at least this many units.
    stock_value_limit  max_value: the end-of-week stock value of each warehouse (units x lowest price).
    lost_sales_limit   max_units or max_share_percent: lost sales over the scope together.
    data_change        field: capacity | price | lead_time | min_order_quantity | demand | supplier_country
                       | new_lane; mode: set | percent_of | change_percent | add; value or text.
                       Changes the data before planning; all other rules then use the changed values.
"""

import copy
import math
from dataclasses import dataclass
from typing import Callable

from planner import MONEY_SCALE, capacity_in_week, price_in_week

# Days in the 13-week planning horizon: "N days of stock" means S * 91 >= N * total forecast.
HORIZON_DAYS = 91


class RuleError(ValueError):
    """The rule data is incomplete or does not fit the data."""


@dataclass(frozen=True)
class RuleType:
    description: str
    validate: Callable[[dict, object], None]
    apply: Callable[[object, object, dict], None]
    describe: Callable[[dict, object], str]


# --- scope helpers -------------------------------------------------------------------------------


def scope_of(rule: dict, field: str, everything) -> list:
    ids = (rule.get("scope") or {}).get(field)
    return list(everything) if ids is None else ids


def first_arrival_week(data, product_id: int) -> int | None:
    """The first week in which a new order of the product can arrive (1 + shortest lead time)."""
    lead_times = [lane["lead_time_weeks"] for (_, p), lane in data.lanes.items() if p == product_id]
    return 1 + min(lead_times) if lead_times else None


def total_forecast(data, product_id: int, warehouse_id: int) -> int:
    return sum(data.demand[product_id, warehouse_id, week] for week in data.weeks)


def units_for(data, product_id: int, warehouse_id: int, unit: str, value: float, rounding: str) -> int:
    """Units for a value in units or days of stock. Minimums round up, maximums round down."""
    exact = value * total_forecast(data, product_id, warehouse_id) / HORIZON_DAYS if unit == "days" else value
    return math.ceil(exact - 1e-9) if rounding == "up" else math.floor(exact + 1e-9)


def selected_lines(model, rule: dict):
    """Order-line keys (supplier, product, warehouse, order week) inside the rule's scope."""
    scope = rule.get("scope") or {}
    filters = [scope.get("suppliers"), scope.get("products"), scope.get("warehouses"), scope.get("weeks")]
    for key in model.quantity:
        if all(allowed is None or key[index] in allowed for index, allowed in enumerate(filters)):
            yield key


def _names(ids, table: dict, everything: str) -> str:
    if ids is None:
        return everything
    names = [table[i]["name"] for i in ids]
    return ", ".join(names) if len(names) <= 8 else f"{', '.join(names[:8])} and {len(names) - 8} more"


def _weeks_text(weeks) -> str:
    if weeks is None:
        return "in every week"
    if weeks == list(range(weeks[0], weeks[-1] + 1)) and len(weeks) > 2:
        return f"in weeks {weeks[0]} to {weeks[-1]}"
    return "in week " + ", ".join(map(str, weeks)) if len(weeks) == 1 else "in weeks " + ", ".join(map(str, weeks))


def scope_text(rule: dict, data, products="every product", suppliers="every supplier") -> str:
    scope = rule.get("scope") or {}
    parts = []
    if scope.get("suppliers") is not None or suppliers != "every supplier":
        parts.append(f"suppliers: {_names(scope.get('suppliers'), data.suppliers, suppliers)}")
    parts.append(f"products: {_names(scope.get('products'), data.products, products)}")
    parts.append(f"warehouses: {_names(scope.get('warehouses'), data.warehouses, 'all')}")
    parts.append(_weeks_text(scope.get("weeks")))
    return "; ".join(parts)


def _param(rule: dict, name: str, kind=(int, float), positive=False, allow_zero=True, required=True):
    value = (rule.get("params") or {}).get(name)
    if value is None:
        if required:
            raise RuleError(f"the parameter {name} is missing")
        return None
    if not isinstance(value, kind) or isinstance(value, bool):
        raise RuleError(f"{name} has the wrong type: {value!r}")
    if isinstance(value, (int, float)) and (value < 0 or (value == 0 and not allow_zero) or (positive and value <= 0)):
        raise RuleError(f"{name} must be positive, got {value!r}")
    return value


def _choice(rule: dict, name: str, options: tuple) -> str:
    value = (rule.get("params") or {}).get(name)
    if value not in options:
        raise RuleError(f"{name} must be one of {', '.join(options)}, got {value!r}")
    return value


# --- stock_bound ---------------------------------------------------------------------------------


def stock_cells(rule: dict, data) -> dict[tuple[int, int, int], int]:
    """(product, warehouse, week) -> bound in units, for the weeks in which the rule applies."""
    params = rule["params"]
    rounding = "up" if params["bound"] == "min" else "down"
    weeks = scope_of(rule, "weeks", data.weeks)
    cells = {}
    for product_id in scope_of(rule, "products", data.products):
        start = first_arrival_week(data, product_id)
        if start is None:
            continue
        for warehouse_id in scope_of(rule, "warehouses", data.warehouses):
            units = units_for(data, product_id, warehouse_id, params["unit"], params["value"], rounding)
            for week in weeks:
                if week >= start:
                    cells[product_id, warehouse_id, week] = units
    return cells


def _validate_stock_bound(rule: dict, data) -> None:
    position = _choice(rule, "position", ("end", "start", "start_on_arrival"))
    bound = _choice(rule, "bound", ("min", "max"))
    _choice(rule, "unit", ("units", "days"))
    _param(rule, "value")
    if position == "start_on_arrival" and bound == "min":
        raise RuleError("a minimum only on arrival is not supported; use the stock at the start or end of the week")
    if bound == "min":
        no_supplier = [data.products[p]["name"] for p in scope_of(rule, "products", data.products)
                       if first_arrival_week(data, p) is None]
        if no_supplier:
            raise RuleError(f"no supplier with a known lead time delivers {', '.join(no_supplier)}")


def _apply_stock_bound(model, data, rule: dict) -> None:
    params = rule["params"]
    arriving = {}  # (product, warehouse, arrival week) -> order lines that arrive then
    if params["position"] == "start_on_arrival":
        for line in model.quantity:
            supplier_id, p, w, order_week = line
            arriving.setdefault((p, w, order_week + data.lanes[supplier_id, p]["lead_time_weeks"]), []).append(line)
    for (product_id, warehouse_id, week), units in stock_cells(rule, data).items():
        key = (product_id, warehouse_id, week)
        if params["position"] == "start_on_arrival":
            # Only weeks in which a NEW order arrives count; existing stock and open orders alone do not.
            for line in arriving.get(key, []):
                model.cp_model.add(model.start_stock[key] <= units).only_enforce_if(model.line_ordered[line])
            continue
        stock = model.end_stock[key] if params["position"] == "end" else model.start_stock[key]
        model.cp_model.add(stock >= units if params["bound"] == "min" else stock <= units)


def _describe_stock_bound(rule: dict, data) -> str:
    params = rule["params"]
    where = {"end": "at the end of each week", "start": "at the start of each week (after deliveries)",
             "start_on_arrival": "in a week in which a new order arrives (stock after the delivery)"}[params["position"]]
    amount = f"{params['value']:g} days of stock" if params["unit"] == "days" else f"{params['value']:,g} units"
    lines = [f"{'At least' if params['bound'] == 'min' else 'At most'} {amount} {where}, "
             f"from the first week a new order can arrive ({scope_text(rule, data)})."]
    if params["unit"] == "days":
        cells = stock_cells(rule, data)
        per_product = {}
        for (p, w, week), units in cells.items():
            per_product.setdefault(p, {})[w] = (units, per_product.get(p, {}).get(w, (units, week))[1])
        for p, warehouses in list(per_product.items())[:12]:
            first = min(week for (q, _, week) in cells if q == p)
            values = ", ".join(f"{data.warehouses[w]['name']} {u:,}" for w, (u, _) in warehouses.items())
            lines.append(f"- {data.products[p]['name']} (from week {first}): {values} units")
        if len(per_product) > 12:
            lines.append(f"- ... and {len(per_product) - 12} more products")
    return "\n".join(lines)


# --- line_limit ----------------------------------------------------------------------------------


def _validate_line_limit(rule: dict, data) -> None:
    params = rule.get("params") or {}
    if all(params.get(k) is None for k in ("max_units", "multiple", "min_units")):
        raise RuleError("a line limit needs max_units, multiple or min_units")
    _param(rule, "max_units", int, required=False)
    _param(rule, "multiple", int, positive=True, required=False)
    _param(rule, "min_units", int, positive=True, required=False)
    unless = params.get("unless_below")
    if unless is not None:
        if params.get("max_units") is None:
            raise RuleError("an exception for low stock needs max_units")
        if unless.get("unit") not in ("units", "days") or not isinstance(unless.get("value"), (int, float)):
            raise RuleError(f"unless_below needs a unit (units or days) and a value, got {unless!r}")


def _apply_line_limit(model, data, rule: dict) -> None:
    params = rule["params"]
    unless = params.get("unless_below")
    for key in selected_lines(model, rule):
        supplier_id, product_id, warehouse_id, week = key
        quantity = model.quantity[key]
        if params.get("max_units") is not None:
            if unless is None:
                model.cp_model.add(quantity <= params["max_units"])
            else:
                # Above the limit only when the stock at the start of the order week is below the threshold.
                threshold = units_for(data, product_id, warehouse_id, unless["unit"], unless["value"], "up")
                above = model.cp_model.new_bool_var(f"above_{rule.get('id')}_{key}")
                model.cp_model.add(quantity <= params["max_units"]).only_enforce_if(above.Not())
                model.cp_model.add(model.start_stock[product_id, warehouse_id, week] <= threshold - 1).only_enforce_if(above)
        if params.get("multiple"):
            multiple = params["multiple"]
            # list(): the proto's repeated field does not support negative indexes (domain[-1] gives domain[0]).
            largest = list(quantity.proto.domain)[-1]
            packs = model.cp_model.new_int_var(0, largest // multiple, f"packs_{rule.get('id')}_{key}")
            model.cp_model.add(quantity == multiple * packs)
        if params.get("min_units"):
            model.cp_model.add(quantity >= params["min_units"]).only_enforce_if(model.line_ordered[key])


def _describe_line_limit(rule: dict, data) -> str:
    params, parts = rule["params"], []
    if params.get("max_units") == 0:
        parts.append("no order line")
    elif params.get("max_units") is not None:
        parts.append(f"each order line has at most {params['max_units']:,} units")
    if params.get("multiple"):
        parts.append(f"each order line is a multiple of {params['multiple']:,} units")
    if params.get("min_units"):
        parts.append(f"each order line has at least {params['min_units']:,} units")
    text = "; ".join(parts)
    unless = params.get("unless_below")
    if unless:
        amount = f"{unless['value']:g} days of stock" if unless["unit"] == "days" else f"{unless['value']:,g} units"
        text += f", unless the product has less than {amount} at the start of the order week"
    return f"{text[0].upper()}{text[1:]} ({scope_text(rule, data, suppliers='every supplier')}). Weeks are order weeks."


# --- total_limit ---------------------------------------------------------------------------------


def _total_expression(model, data, rule: dict):
    """The measure as an integer expression; spend is in thousandths of a euro (MONEY_SCALE)."""
    measure = rule["params"]["measure"]
    keys = list(selected_lines(model, rule))
    if measure == "quantity":
        return sum(model.quantity[key] for key in keys), 1
    if measure == "spend":
        return sum(round(price_in_week(data.lanes[key[0], key[1]], key[3]) * MONEY_SCALE) * model.quantity[key]
                   for key in keys), MONEY_SCALE
    orders = {}
    for key in keys:
        orders.setdefault((key[0], key[2], key[3]), []).append(model.line_ordered[key])
    indicators = []
    for order_key, lines in orders.items():
        placed = model.cp_model.new_bool_var(f"order_{rule.get('id')}_{order_key}")
        model.cp_model.add_max_equality(placed, lines)
        indicators.append(placed)
    return sum(indicators), 1


def _validate_total_limit(rule: dict, data) -> None:
    _choice(rule, "measure", ("quantity", "spend", "orders"))
    _choice(rule, "op", ("<=", ">="))
    _param(rule, "value")
    _param(rule, "penalty_per_unit", required=False)


def _apply_total_limit(model, data, rule: dict) -> None:
    params = rule["params"]
    expression, scale = _total_expression(model, data, rule)
    limit = round(params["value"] * scale)
    penalty = params.get("penalty_per_unit")
    if penalty is None:
        model.cp_model.add(expression <= limit if params["op"] == "<=" else expression >= limit)
        return
    # Soft limit: gap (in whole units or euros) beyond the limit, each costing the penalty.
    gap = model.cp_model.new_int_var(0, 10**12, f"gap_{rule.get('id')}")
    excess = expression - limit if params["op"] == "<=" else limit - expression
    model.cp_model.add(scale * gap >= excess)
    model.cost_terms.append(round(penalty * MONEY_SCALE) * gap)


def _describe_total_limit(rule: dict, data) -> str:
    params = rule["params"]
    what = {"quantity": "units ordered", "spend": "euros spent on purchases (quantity x price)",
            "orders": "orders placed"}[params["measure"]]
    value = f"{params['value']:,.0f} euros" if params["measure"] == "spend" else f"{params['value']:,g}"
    if params.get("penalty_per_unit") is not None and params["value"] == 0 and params["op"] == "<=":
        unit = {"quantity": "unit", "spend": "euro", "orders": "order"}[params["measure"]]
        return f"Extra cost of {params['penalty_per_unit']:,g} euros per {unit} ({scope_text(rule, data)})."
    text = f"Total {what}: {'at most' if params['op'] == '<=' else 'at least'} {value} ({scope_text(rule, data)})."
    if params.get("penalty_per_unit") is not None:
        text += f" Soft limit: each unit beyond it costs {params['penalty_per_unit']:,g} euros."
    return text + " Orders count in the week in which they are placed."


# --- order_minimum, stock_value_limit, lost_sales_limit --------------------------------------------


def _validate_order_minimum(rule: dict, data) -> None:
    _param(rule, "min_units", int, positive=True)


def _apply_order_minimum(model, data, rule: dict) -> None:
    orders = {}
    for key in selected_lines(model, rule):
        orders.setdefault((key[0], key[2], key[3]), []).append(key)
    for order_key, keys in orders.items():
        placed = model.cp_model.new_bool_var(f"min_order_{rule.get('id')}_{order_key}")
        model.cp_model.add_max_equality(placed, [model.line_ordered[key] for key in keys])
        model.cp_model.add(sum(model.quantity[key] for key in keys) >= rule["params"]["min_units"]).only_enforce_if(placed)


def _describe_order_minimum(rule: dict, data) -> str:
    return (f"Each order (one supplier, one warehouse, one week) has at least {rule['params']['min_units']:,} units "
            f"of the products in scope ({scope_text(rule, data)}).")


def _validate_stock_value_limit(rule: dict, data) -> None:
    _param(rule, "max_value", positive=True)


def _apply_stock_value_limit(model, data, rule: dict) -> None:
    products = scope_of(rule, "products", data.products)
    for warehouse_id in scope_of(rule, "warehouses", data.warehouses):
        for week in scope_of(rule, "weeks", data.weeks):
            value = sum(round(data.lowest_price[p] * MONEY_SCALE) * model.end_stock[p, warehouse_id, week] for p in products)
            model.cp_model.add(value <= round(rule["params"]["max_value"] * MONEY_SCALE))


def _describe_stock_value_limit(rule: dict, data) -> str:
    return (f"The stock of each warehouse is worth at most {rule['params']['max_value']:,.0f} euros at the end of each "
            f"week, valued at the lowest purchase price ({scope_text(rule, data)}).")


def _lost_sales_cap(rule: dict, data) -> int:
    params = rule["params"]
    if params.get("max_units") is not None:
        return params["max_units"]
    demand = sum(data.demand[p, w, t] for p in scope_of(rule, "products", data.products)
                 for w in scope_of(rule, "warehouses", data.warehouses) for t in scope_of(rule, "weeks", data.weeks))
    return math.floor(params["max_share_percent"] / 100 * demand + 1e-9)


def _validate_lost_sales_limit(rule: dict, data) -> None:
    params = rule.get("params") or {}
    if params.get("max_units") is None and params.get("max_share_percent") is None:
        raise RuleError("a lost-sales limit needs max_units or max_share_percent")
    _param(rule, "max_units", int, required=False)
    _param(rule, "max_share_percent", required=False)


def _apply_lost_sales_limit(model, data, rule: dict) -> None:
    lost = [model.lost_sales[p, w, t] for p in scope_of(rule, "products", data.products)
            for w in scope_of(rule, "warehouses", data.warehouses) for t in scope_of(rule, "weeks", data.weeks)]
    model.cp_model.add(sum(lost) <= _lost_sales_cap(rule, data))


def _describe_lost_sales_limit(rule: dict, data) -> str:
    return f"At most {_lost_sales_cap(rule, data):,} units of lost sales in total ({scope_text(rule, data)})."


# --- data_change ---------------------------------------------------------------------------------

DATA_FIELDS = ("capacity", "price", "lead_time", "min_order_quantity", "demand", "supplier_country", "new_lane")


def _changed(old: float, mode: str, value: float) -> float:
    return {"set": value, "percent_of": old * value / 100, "change_percent": old * (1 + value / 100),
            "add": old + value}[mode]


def _validate_data_change(rule: dict, data) -> None:
    field = _choice(rule, "field", DATA_FIELDS)
    scope = rule.get("scope") or {}
    if field == "supplier_country":
        if not scope.get("suppliers") or not (rule["params"].get("text") or "").strip():
            raise RuleError("a country change needs the supplier and the country")
        return
    if field == "new_lane":
        if len(scope.get("suppliers") or []) != 1 or len(scope.get("products") or []) != 1:
            raise RuleError("a new supplier offer needs exactly one supplier and one product")
        for name in ("price", "lead_time_weeks", "min_order_quantity"):
            if not isinstance(rule["params"].get(name), (int, float)):
                raise RuleError(f"a new supplier offer needs {name}")
        return
    _choice(rule, "mode", ("set", "percent_of", "change_percent", "add"))
    _param(rule, "value", allow_zero=True)
    if field in ("price", "lead_time", "min_order_quantity"):
        lanes = [lane for lane in _lanes_in_scope(rule, data)]
        if not lanes:
            raise RuleError("no supplier offers these products")


def _lanes_in_scope(rule: dict, data):
    scope = rule.get("scope") or {}
    suppliers, products = scope.get("suppliers"), scope.get("products")
    keys = list(data.lanes) + [(lane["SupplierId"], lane["ProductId"]) for lane in data.skipped_lanes]
    return [k for k in keys if (suppliers is None or k[0] in suppliers) and (products is None or k[1] in products)]


def apply_data_changes(data, rules: list[dict]):
    """A copy of the data with all data_change rules applied, in order."""
    changes = [rule for rule in rules if rule["type"] == "data_change"]
    if not changes:
        return data
    data = copy.deepcopy(data)
    for rule in changes:
        params, scope = rule["params"], rule.get("scope") or {}
        field = params["field"]
        weeks = scope.get("weeks")
        if field == "capacity":
            for w in scope_of(rule, "warehouses", data.warehouses):
                warehouse = data.warehouses[w]
                for week in weeks or data.weeks:
                    warehouse["capacity_by_week"][week] = math.floor(
                        _changed(capacity_in_week(warehouse, week), params["mode"], params["value"]) + 1e-9)
        elif field == "demand":
            for p in scope_of(rule, "products", data.products):
                for w in scope_of(rule, "warehouses", data.warehouses):
                    for week in weeks or data.weeks:
                        data.demand[p, w, week] = max(0, round(_changed(data.demand[p, w, week], params["mode"], params["value"])))
        elif field == "supplier_country":
            for s in scope["suppliers"]:
                data.suppliers[s]["country"] = params["text"].strip()
        elif field == "new_lane":
            s, p = scope["suppliers"][0], scope["products"][0]
            data.lanes[s, p] = {"price": params["price"], "price_by_week": {}, "lead_time_weeks": params["lead_time_weeks"],
                                "min_order_quantity": params["min_order_quantity"]}
            data.skipped_lanes = [l for l in data.skipped_lanes if (l["SupplierId"], l["ProductId"]) != (s, p)]
        else:
            for s, p in _lanes_in_scope(rule, data):
                if (s, p) not in data.lanes:  # a lane without lead time comes back when the rule supplies it
                    skipped = next(l for l in data.skipped_lanes if (l["SupplierId"], l["ProductId"]) == (s, p))
                    if field != "lead_time":
                        continue
                    data.lanes[s, p] = {"price": skipped["price"], "price_by_week": {}, "lead_time_weeks": 0,
                                        "min_order_quantity": skipped["min_order_quantity"]}
                    data.skipped_lanes = [l for l in data.skipped_lanes if l is not skipped]
                    data.lanes[s, p]["lead_time_weeks"] = max(0, round(params["value"]))
                    continue
                lane = data.lanes[s, p]
                if field == "price":
                    for week in weeks or data.weeks:
                        lane["price_by_week"][week] = round(_changed(price_in_week(lane, week), params["mode"], params["value"]), 4)
                elif field == "lead_time":
                    lane["lead_time_weeks"] = max(0, round(_changed(lane["lead_time_weeks"], params["mode"], params["value"])))
                else:
                    lane["min_order_quantity"] = max(1, round(_changed(lane["min_order_quantity"], params["mode"], params["value"])))
    # The remaining stock is valued at the lowest price of the last week, over all offers of the product.
    last = data.weeks[-1]
    for p in data.products:
        prices = [price_in_week(lane, last) for (s, q), lane in data.lanes.items() if q == p]
        prices += [lane["price"] for lane in data.skipped_lanes if lane["ProductId"] == p]
        if prices:
            data.lowest_price[p] = min(prices)
    return data


def _apply_nothing(model, data, rule: dict) -> None:
    """Data changes act on the data before the model is built (apply_data_changes)."""


def _describe_data_change(rule: dict, data) -> str:
    params, scope = rule["params"], rule.get("scope") or {}
    field = params["field"]
    if field == "supplier_country":
        return f"Data change: {_names(scope['suppliers'], data.suppliers, '')} is in {params['text']}."
    if field == "new_lane":
        return (f"Data change: {_names(scope['suppliers'], data.suppliers, '')} offers "
                f"{_names(scope['products'], data.products, '')} at {params['price']:,g} euros, lead time "
                f"{params['lead_time_weeks']} weeks, minimum order {params['min_order_quantity']:,}.")
    how = {"set": f"set to {params['value']:,g}", "percent_of": f"{params['value']:g}% of the current value",
           "change_percent": f"changed by {params['value']:+g}%", "add": f"changed by {params['value']:+,g}"}[params["mode"]]
    label = {"capacity": "warehouse capacity", "price": "purchase price (in the order week)", "lead_time": "lead time (weeks)",
             "min_order_quantity": "minimum order quantity", "demand": "forecast demand"}[field]
    return f"Data change: {label} {how} ({scope_text(rule, data)})."


# --- registry ------------------------------------------------------------------------------------

REGISTRY: dict[str, RuleType] = {
    "stock_bound": RuleType("Minimum or maximum stock, in units or days of demand.",
                            _validate_stock_bound, _apply_stock_bound, _describe_stock_bound),
    "line_limit": RuleType("Limits on each order line: maximum (0 blocks), multiple, minimum; optional low-stock exception.",
                           _validate_line_limit, _apply_line_limit, _describe_line_limit),
    "total_limit": RuleType("A total of units, spend or orders over a scope; hard, or soft with a penalty.",
                            _validate_total_limit, _apply_total_limit, _describe_total_limit),
    "order_minimum": RuleType("Each order to a supplier has at least N units.",
                              _validate_order_minimum, _apply_order_minimum, _describe_order_minimum),
    "stock_value_limit": RuleType("The value of the stock in a warehouse is at most X euros.",
                                  _validate_stock_value_limit, _apply_stock_value_limit, _describe_stock_value_limit),
    "lost_sales_limit": RuleType("Lost sales over a scope are at most N units or a share of demand.",
                                 _validate_lost_sales_limit, _apply_lost_sales_limit, _describe_lost_sales_limit),
    "data_change": RuleType("A changed value in the data: capacity, price, lead time, minimum order, demand, ...",
                            _validate_data_change, _apply_nothing, _describe_data_change),
}


def validate(rule: dict, data) -> None:
    rule_type = REGISTRY.get(rule.get("type"))
    if rule_type is None:
        raise RuleError(f"unknown rule type {rule.get('type')!r}")
    rule_type.validate(rule, data)


def apply_all(model, data, rules: list[dict]) -> None:
    """Add the constraints of all rules. `data` must already contain the data changes (apply_data_changes)."""
    for rule in rules:
        REGISTRY[rule["type"]].apply(model, data, rule)


def describe(rule: dict, data) -> str:
    return REGISTRY[rule["type"]].describe(rule, data)


def affected_products(rule: dict, data) -> list[int]:
    """The products whose orders the rule can change, for the explanation of a new plan."""
    scope = rule.get("scope") or {}
    if scope.get("products") is not None:
        return scope["products"]
    if scope.get("suppliers") is not None:
        return sorted({p for (s, p) in data.lanes if s in scope["suppliers"]})
    return sorted(data.products)

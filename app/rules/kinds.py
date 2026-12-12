"""The kind registry: how each rule kind turns into checks, data changes and extra costs.

Each kind is a small compile function over the general rule parts (selectors, weeks,
params, unless). Supporting a new concept means adding one entry here; the solver
already understands every checker check type. Checks in OWN_CHECK_TYPES are not
checker check types: the engine verifies them itself and keeps them from the checker.
"""

import dataclasses
import math
from collections.abc import Callable

from app import data_audit, dataset
from app.rules import resolve, schema

DATA_CHANGE_KEYS = ("lane", "price", "lead_time", "min_order_quantity", "demand", "capacity")
WAREHOUSE_STOCK_MIN = "warehouse_end_stock_min"
OWN_CHECK_TYPES = (WAREHOUSE_STOCK_MIN,)


@dataclasses.dataclass
class Compiled:
    """What one rule contributes, in the checker's terms."""

    checks: list[dict] = dataclasses.field(default_factory=list)
    data_changes: dict[str, list[dict]] = dataclasses.field(default_factory=dict)
    extra_costs: list[dict] = dataclasses.field(default_factory=list)
    supplier_countries: dict[int, str] = dataclasses.field(default_factory=dict)
    product_shelf_life: dict[int, int] = dataclasses.field(default_factory=dict)
    issues: list[resolve.Issue] = dataclasses.field(default_factory=list)
    scope: dict = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Kind:
    """One rule kind."""

    name: str
    summary: str
    params: str
    compile: Callable[[schema.Rule, resolve.Resolver], Compiled]
    changes_data: bool = False


class RuleValueError(ValueError):
    """A rule lacks a value that its kind needs, or has a value that makes no sense."""


def _require(rule: schema.Rule, *names: str) -> None:
    missing = [name for name in names if getattr(rule.params, name) is None]
    if missing:
        raise RuleValueError(f"The rule of kind {rule.kind} needs {', '.join(missing)}.")


def _products_or_all(rule: schema.Rule, resolver: resolve.Resolver, compiled: Compiled) -> list[int]:
    if rule.products.is_empty():
        return sorted(resolver.data["products"])
    products, issues = resolver.products(rule.products)
    compiled.issues += issues
    return products


def _product_filter(rule: schema.Rule, resolver: resolve.Resolver, compiled: Compiled) -> list[int] | None:
    """Return a checker filter: None when the rule covers all products."""
    selector = rule.products
    if selector.is_empty():
        return None
    products, issues = resolver.products(selector)
    compiled.issues += issues
    if len(products) == len(resolver.data["products"]):
        return None
    return products


def _supplier_filter(rule: schema.Rule, resolver: resolve.Resolver, compiled: Compiled) -> list[int] | None:
    suppliers, issues = resolver.suppliers(rule.suppliers)
    compiled.issues += issues
    if suppliers is not None and len(suppliers) == len(resolver.data["suppliers"]):
        return None
    return suppliers


def _week_filter(rule: schema.Rule, resolver: resolve.Resolver) -> list[int] | None:
    if rule.weeks.is_empty():
        return None
    return resolver.weeks(rule.weeks)


def _warehouses(rule: schema.Rule, resolver: resolve.Resolver) -> list[int]:
    return resolver.warehouses(rule.warehouses) or sorted(resolver.data["warehouses"])


def _check_nonempty(values: list, what: str, rule: schema.Rule, compiled: Compiled) -> None:
    if values:
        return
    # An empty scope caused by missing or wrong data is a data gap, not a vague rule.
    gaps = [issue for issue in compiled.issues if issue.code != "note"]
    if gaps:
        raise resolve.ResolveError(gaps)
    raise RuleValueError(f"The rule '{rule.description or rule.kind}' covers no {what}.")


def _days_for(rule: schema.Rule, resolver: resolve.Resolver, product_id: int, compiled: Compiled) -> float | None:
    """Return the number of days for a product, reporting bad shelf-life values."""
    if rule.params.days_from == "shelf_life":
        product = resolver.data["products"][product_id]
        days = product["shelf_life_days"]
        if days is None or days <= 0:
            compiled.issues.append(
                resolve.Issue(
                    "bad_value",
                    f"{product['name']} has a shelf life of {days} days in the data, which cannot be right.",
                    (product["name"], "shelf life"),
                )
            )
            return None
        if rule.params.percent_of is None:
            return float(days)
        if rule.params.percent_of <= 0:
            raise RuleValueError("The share of the shelf life must be above 0 %.")
        return days * rule.params.percent_of / 100
    return rule.params.days


def _stock_items(rule: schema.Rule, resolver: resolve.Resolver, compiled: Compiled, maximum: bool) -> list[list]:
    if rule.params.days is None and rule.params.units is None and rule.params.days_from is None:
        raise RuleValueError("A stock rule needs days or units.")
    data = resolver.data
    products = _products_or_all(rule, resolver, compiled)
    _check_nonempty(products, "products", rule, compiled)
    warehouses = _warehouses(rule, resolver)
    weeks = resolver.weeks(rule.weeks)
    _check_nonempty(weeks, "weeks", rule, compiled)
    items = []
    for product_id in products:
        first = dataset.first_arrival_week(data, product_id)
        if first is None:
            compiled.issues.append(
                resolve.Issue(
                    "missing_value",
                    f"{data['products'][product_id]['name']} has no supplier with a known lead time, "
                    "so no order of it can arrive in the plan.",
                    (data["products"][product_id]["name"], "lead time"),
                )
            )
            continue
        days = _days_for(rule, resolver, product_id, compiled)
        if days is None and rule.params.units is None:
            continue
        for warehouse_id in warehouses:
            if rule.params.units is not None:
                units = rule.params.units
            elif maximum:
                units = dataset.units_for_days_max(data, product_id, warehouse_id, days)
            else:
                units = dataset.units_for_days_min(data, product_id, warehouse_id, days)
            items += [[product_id, warehouse_id, week, units] for week in weeks if week >= first]
    compiled.scope = {"products": products, "warehouses": warehouses, "weeks": weeks}
    return items


def compile_min_stock(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    check_type = "start_stock_min" if rule.params.at == "start" else "end_stock_min"
    compiled.checks.append({"type": check_type, "items": _stock_items(rule, resolver, compiled, maximum=False)})
    return compiled


def compile_max_stock_on_arrival(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    items = _stock_items(rule, resolver, compiled, maximum=True)
    compiled.checks.append({"type": "start_stock_max_on_arrival", "items": items})
    return compiled


def compile_warehouse_stock_min(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    """A floor on the total end stock of a warehouse (all products, or the selected ones) in each selected week."""
    _require(rule, "units")
    if rule.params.units < 0:
        raise RuleValueError("A minimum stock cannot be negative.")
    compiled = Compiled()
    products = _product_filter(rule, resolver, compiled)
    if products is not None:
        _check_nonempty(products, "products", rule, compiled)
    warehouses = _warehouses(rule, resolver)
    weeks = resolver.weeks(rule.weeks)
    _check_nonempty(weeks, "weeks", rule, compiled)
    items = [[warehouse_id, week, rule.params.units] for warehouse_id in warehouses for week in weeks]
    compiled.checks.append({"type": WAREHOUSE_STOCK_MIN, "products": products, "items": items})
    compiled.scope = {"products": products, "warehouses": warehouses, "weeks": weeks}
    return compiled


def compile_order_limit(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    data = resolver.data
    suppliers = _supplier_filter(rule, resolver, compiled)
    products = _product_filter(rule, resolver, compiled)
    warehouses = _warehouses(rule, resolver)
    weeks = resolver.weeks(rule.weeks)
    _check_nonempty(weeks, "weeks", rule, compiled)
    maximum = rule.params.max_units if rule.params.max_units is not None else 0
    items = []
    lanes = sorted(
        (supplier_id, product_id)
        for supplier_id, product_id in data["lanes"]
        if (suppliers is None or supplier_id in suppliers) and (products is None or product_id in products)
    )
    if lanes or not _only_allowed_suppliers_sell(rule, products, maximum, data):
        _check_nonempty(lanes, "supplier and product pairs", rule, compiled)
    else:
        allowed = ", ".join(rule.suppliers.exclude_names)
        compiled.issues.append(
            resolve.Issue(
                "note",
                f"{allowed} is already the only supplier of these products, so this part changes no order.",
                tuple(rule.suppliers.exclude_names),
            )
        )
    for supplier_id, product_id in lanes:
        for warehouse_id in warehouses:
            threshold = None
            if rule.unless.stock_days_below is not None:
                threshold = dataset.units_for_days_min(data, product_id, warehouse_id, rule.unless.stock_days_below)
            elif rule.unless.stock_units_below is not None:
                threshold = rule.unless.stock_units_below
            for week in weeks:
                if dataset.line_exists(data, supplier_id, product_id, week):
                    items.append([supplier_id, product_id, warehouse_id, week, maximum, threshold])
    if maximum == 0 and weeks and set(range(min(weeks), max(data["weeks"]) + 1)) <= set(weeks):
        _report_unreachable_products(lanes, resolver, compiled)
        if rule.suppliers.exclude_names:
            _report_products_without_allowed_supplier(rule, lanes, resolver, compiled)
    compiled.checks.append({"type": "line_max", "items": items})
    compiled.scope = {"suppliers": suppliers, "products": products, "warehouses": warehouses, "weeks": weeks}
    return compiled


def _only_allowed_suppliers_sell(rule: schema.Rule, products: list[int] | None, maximum: int, data: dict) -> bool:
    """Whether an only-from rule blocks nothing because the kept suppliers already are the only ones."""
    if maximum != 0 or not rule.suppliers.exclude_names or products is None:
        return False
    return any(product_id in products for _, product_id in data["lanes"])


def _report_products_without_allowed_supplier(
    rule: schema.Rule, blocked: list[tuple], resolver: resolve.Resolver, compiled: Compiled
) -> None:
    """Report products that none of the suppliers a rule keeps can deliver, so they could not be bought at all."""
    data = resolver.data
    blocked_set = set(blocked)
    allowed = ", ".join(rule.suppliers.exclude_names)
    for product_id in sorted({product_id for _, product_id in blocked}):
        if any(key[1] == product_id and key not in blocked_set for key in data["lanes"]):
            continue
        product = data["products"][product_id]["name"]
        compiled.issues.append(
            resolve.Issue(
                "no_supply",
                f"{allowed} does not supply {product} in the data, so with this rule {product} "
                "could not be bought at all.",
                (product, *rule.suppliers.exclude_names),
            )
        )


def _report_unreachable_products(blocked: list[tuple], resolver: resolve.Resolver, compiled: Compiled) -> None:
    """Report products whose only remaining suppliers lack a lead time or have a wrong price for the rest of the plan."""
    data = resolver.data
    blocked_set = set(blocked)
    bad_prices = {
        finding.entity_id: finding
        for finding in resolver.audit_findings
        if finding.entity == "lane" and finding.field == "Price"
    }
    for product_id in sorted({product_id for _, product_id in blocked}):
        remaining = [key for key in data["lanes"] if key[1] == product_id and key not in blocked_set]
        problems = []
        for supplier_id, _ in remaining:
            supplier = data["suppliers"][supplier_id]["name"]
            finding = bad_prices.get(f"{supplier_id}/{product_id}")
            if finding is not None and data["lanes"][supplier_id, product_id]["price"] != finding.value:
                finding = None
            if data["lanes"][supplier_id, product_id]["lead_time_weeks"] is None:
                problems.append(("missing_value", supplier, f"the lead time of {supplier} is missing in the data"))
            elif finding is not None:
                problems.append(
                    ("bad_value", supplier, f"the price of {supplier} ({finding.value:g} euros) looks wrong: {finding.hint}")
                )
        if remaining and len(problems) == len(remaining):
            product = data["products"][product_id]["name"]
            names = [supplier for _, supplier, _ in problems]
            code = "missing_value" if any(code == "missing_value" for code, _, _ in problems) else "bad_value"
            compiled.issues.append(
                resolve.Issue(
                    code,
                    f"{product} could then only come from {', '.join(names)}, but "
                    + "; ".join(text for _, _, text in problems) + ".",
                    (product, *names, "price" if code == "bad_value" else "lead time"),
                )
            )


def _filters(rule: schema.Rule, resolver: resolve.Resolver, compiled: Compiled) -> dict:
    filters = {
        "suppliers": _supplier_filter(rule, resolver, compiled),
        "products": _product_filter(rule, resolver, compiled),
        "warehouses": resolver.warehouses(rule.warehouses),
        "weeks": _week_filter(rule, resolver),
    }
    if filters["products"] is not None:
        _check_nonempty(filters["products"], "products", rule, compiled)
    compiled.scope = dict(filters)
    return filters


def _split_each(filters: dict, each: list[str], resolver: resolve.Resolver) -> list[dict]:
    """Split checker filters into one filter set per group (per week, month, supplier, ...).

    Supplier and product groups keep only values with a supply lane inside the other filters, so a
    ">=" limit never gets a group that cannot order anything.
    """
    data = resolver.data
    groups = [dict(filters)]
    for dimension in dict.fromkeys(each):
        split = []
        for group in groups:
            if dimension in ("week", "month"):
                if "weeks" not in group:
                    raise RuleValueError(f"This kind of rule cannot hold separately per {dimension}.")
                buckets: dict = {}
                for week in group["weeks"] if group["weeks"] is not None else data["weeks"]:
                    key = week if dimension == "week" else resolver.month_of(week)
                    buckets.setdefault(key, []).append(week)
                split += [{**group, "weeks": weeks} for _, weeks in sorted(buckets.items())]
                continue
            key = dimension + "s"
            if key not in group:
                raise RuleValueError(f"This kind of rule cannot hold separately per {dimension}.")
            values = group[key] if group[key] is not None else sorted(data[key])
            if dimension == "supplier":
                values = [
                    value for value in values
                    if any(sid == value and (group.get("products") is None or pid in group["products"])
                           for sid, pid in data["lanes"])
                ]
            elif dimension == "product" and group.get("suppliers") is not None:
                values = [value for value in values if any(
                    pid == value and sid in group["suppliers"] for sid, pid in data["lanes"])]
            split += [{**group, key: [value]} for value in values]
        groups = split
    if not groups:
        raise RuleValueError("The rule covers no order lines after splitting it into groups.")
    return groups


def compile_sum_limit(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    _require(rule, "measure", "value")
    compiled = Compiled()
    filters = _filters(rule, resolver, compiled)
    for group in _split_each(filters, rule.params.each, resolver):
        check = {"type": "sum", "measure": rule.params.measure, **group}
        check.update({"op": rule.params.op or "<=", "value": rule.params.value, "penalty": rule.params.penalty})
        compiled.checks.append(check)
    _report_capped_supply(rule, filters, resolver, compiled)
    return compiled


def _report_capped_supply(rule: schema.Rule, filters: dict, resolver: resolve.Resolver, compiled: Compiled) -> None:
    """Report the other suppliers of a product when a hard cap on its suppliers leaves part of its need to them."""
    params = rule.params
    if params.measure != "quantity" or (params.op or "<=") != "<=" or params.penalty is not None or params.each:
        return
    if filters["suppliers"] is None or filters["weeks"] is not None:
        return
    data = resolver.data
    capped = sorted(
        (supplier_id, product_id)
        for supplier_id, product_id in data["lanes"]
        if supplier_id in filters["suppliers"] and (filters["products"] is None or product_id in filters["products"])
    )
    short = []
    for product_id in sorted({product_id for _, product_id in capped}):
        warehouses = filters["warehouses"] or sorted(data["warehouses"])
        need = sum(
            dataset.demand_total(data, product_id, warehouse_id)
            - data["stock"].get((product_id, warehouse_id), 0)
            - sum(data["open_arrivals"].get((product_id, warehouse_id, week), 0) for week in data["weeks"])
            for warehouse_id in warehouses
        )
        if need > params.value:
            short += [lane for lane in capped if lane[1] == product_id]
    if short:
        _report_unreachable_products(short, resolver, compiled)


def compile_order_size_min(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    _require(rule, "value")
    compiled = Compiled()
    check = {"type": "order_size_min", **_filters(rule, resolver, compiled), "value": rule.params.value}
    compiled.checks.append(check)
    return compiled


def compile_line_multiple(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    _require(rule, "multiple")
    if rule.params.multiple <= 0:
        raise RuleValueError("A multiple must be a positive whole number.")
    compiled = Compiled()
    check = {"type": "multiple", **_filters(rule, resolver, compiled), "multiple": rule.params.multiple}
    compiled.checks.append(check)
    return compiled


def compile_lost_sales_max(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    data = resolver.data
    filters = _filters(rule, resolver, compiled)
    value = rule.params.value if rule.params.value is not None else (rule.params.units or 0)
    base = {key: filters[key] for key in ("products", "warehouses", "weeks")}
    for group in _split_each(base, rule.params.each, resolver):
        if value > 0:
            compiled.checks.append({"type": "lost_sales_max", **group, "value": value})
            continue
        # No lost sales at all: like safety stock, from the first week in which a new order can arrive.
        # The sum of non-negative lost sales is zero only if each product's part is zero, so the split is exact.
        for product_id in group["products"] or sorted(data["products"]):
            first = dataset.first_arrival_week(data, product_id)
            weeks = [week for week in group["weeks"] or data["weeks"] if first is not None and week >= first]
            if weeks:
                compiled.checks.append(
                    {"type": "lost_sales_max", **group, "products": [product_id], "weeks": weeks, "value": 0}
                )
    return compiled


def compile_stock_value_max(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    _require(rule, "value")
    compiled = Compiled()
    data = resolver.data
    products = _products_or_all(rule, resolver, compiled)
    warehouses = _warehouses(rule, resolver)
    weeks = resolver.weeks(rule.weeks)
    unit_values = {}
    for product_id in products:
        prices = [
            dataset.price_in_week(lane, data["weeks"][-1])
            for (_, lane_product), lane in data["lanes"].items()
            if lane_product == product_id
        ]
        if prices:
            unit_values[str(product_id)] = min(prices)
    items = [[warehouse_id, week, rule.params.value] for warehouse_id in warehouses for week in weeks]
    compiled.checks.append({"type": "stock_value_max", "items": items, "unit_values": unit_values})
    compiled.scope = {"products": products, "warehouses": warehouses, "weeks": weeks}
    return compiled


def compile_total_cost_max(rule: schema.Rule, _resolver: resolve.Resolver) -> Compiled:
    _require(rule, "value")
    return Compiled(checks=[{"type": "cost_max", "value": rule.params.value}])


def compile_extra_cost(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    _require(rule, "amount", "per")
    compiled = Compiled()
    compiled.extra_costs.append({**_filters(rule, resolver, compiled), "amount": rule.params.amount, "per": rule.params.per})
    return compiled


# Data changes ------------------------------------------------------------------------------


def _lanes_in_scope(rule: schema.Rule, resolver: resolve.Resolver, compiled: Compiled) -> list[tuple[int, int]]:
    suppliers = _supplier_filter(rule, resolver, compiled)
    products = _product_filter(rule, resolver, compiled)
    lanes = sorted(
        key
        for key in resolver.data["lanes"]
        if (suppliers is None or key[0] in suppliers) and (products is None or key[1] in products)
    )
    _check_nonempty(lanes, "supplier and product pairs", rule, compiled)
    compiled.scope = {"lanes": lanes}
    return lanes


def _changed(current: float, params: schema.Params) -> float:
    if params.percent_change is not None:
        return current * (1 + params.percent_change / 100)
    if params.percent_of is not None:
        return current * params.percent_of / 100
    raise RuleValueError("The change needs a new value or a percentage.")


def compile_lane_add(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    data = resolver.data
    if len(rule.suppliers.names) != 1 or len(rule.products.names) < 1:
        raise RuleValueError("A new supply lane needs exactly one supplier and at least one product.")
    supplier_id = resolve.match_name(rule.suppliers.names[0], resolver.supplier_names(), "supplier")
    products, issues = resolver.products(rule.products)
    compiled.issues += issues
    for product_id in products:
        current = data["lanes"].get((supplier_id, product_id), {})
        lane = {
            "supplier": supplier_id,
            "product": product_id,
            "price": rule.params.price if rule.params.price is not None else current.get("price"),
            "lead_time_weeks": (
                rule.params.lead_time_weeks
                if rule.params.lead_time_weeks is not None
                else current.get("lead_time_weeks")
            ),
            "min_order_quantity": (
                rule.params.min_order_quantity
                if rule.params.min_order_quantity is not None
                else current.get("min_order_quantity", 1)
            ),
        }
        for field in ("price", "lead_time_weeks"):
            if lane[field] is None:
                compiled.issues.append(
                    resolve.Issue(
                        "missing_value",
                        f"The new supply of {data['products'][product_id]['name']} from "
                        f"{data['suppliers'][supplier_id]['name']} has no {field.replace('_', ' ')}.",
                        (data["suppliers"][supplier_id]["name"], field.replace("_weeks", "").replace("_", " ")),
                    )
                )
        compiled.data_changes.setdefault("lane", []).append(lane)
    compiled.scope = {"lanes": [(supplier_id, product_id) for product_id in products]}
    return compiled


def compile_price_change(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    data = resolver.data
    weeks = _week_filter(rule, resolver)
    findings = {
        (finding.entity_id, finding.field): finding for finding in _audit_findings(resolver) if finding.entity == "lane"
    }
    for supplier_id, product_id in _lanes_in_scope(rule, resolver, compiled):
        lane = data["lanes"][supplier_id, product_id]
        if rule.params.price is not None:
            price = rule.params.price
        else:
            finding = findings.get((f"{supplier_id}/{product_id}", "Price"))
            if finding is not None:
                compiled.issues.append(
                    resolve.Issue(
                        "bad_value",
                        f"The price of {finding.name} is {finding.value}, which looks wrong ({finding.hint}). "
                        "A percentage change would build on a wrong value.",
                        (data["suppliers"][supplier_id]["name"], data["products"][product_id]["name"], "price"),
                    )
                )
            price = round(_changed(lane["price"], rule.params), 6)
        change = {"supplier": supplier_id, "product": product_id, "price": price}
        if weeks is not None:
            change["weeks"] = weeks
        compiled.data_changes.setdefault("price", []).append(change)
    compiled.scope["weeks"] = weeks
    return compiled


def compile_lead_time_change(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    _require(rule, "lead_time_weeks")
    if rule.params.lead_time_weeks <= 0:
        raise RuleValueError("A lead time must be at least one week.")
    compiled = Compiled()
    for supplier_id, product_id in _lanes_in_scope(rule, resolver, compiled):
        compiled.data_changes.setdefault("lead_time", []).append(
            {"supplier": supplier_id, "product": product_id, "lead_time_weeks": rule.params.lead_time_weeks}
        )
    return compiled


def compile_moq_change(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    data = resolver.data
    for supplier_id, product_id in _lanes_in_scope(rule, resolver, compiled):
        current = data["lanes"][supplier_id, product_id]["min_order_quantity"]
        value = rule.params.min_order_quantity
        if value is None:
            value = math.ceil(_changed(current, rule.params))
        compiled.data_changes.setdefault("min_order_quantity", []).append(
            {"supplier": supplier_id, "product": product_id, "min_order_quantity": value}
        )
    return compiled


def compile_demand_change(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    data = resolver.data
    products = _products_or_all(rule, resolver, compiled)
    warehouses = _warehouses(rule, resolver)
    weeks = resolver.weeks(rule.weeks)
    for product_id in products:
        for warehouse_id in warehouses:
            for week in weeks:
                current = data["demand"].get((product_id, warehouse_id, week), 0)
                if rule.params.quantity is not None:
                    quantity = rule.params.quantity
                else:
                    quantity = math.floor(_changed(current, rule.params) + 0.5)
                compiled.data_changes.setdefault("demand", []).append(
                    {"product": product_id, "warehouse": warehouse_id, "week": week, "quantity": max(quantity, 0)}
                )
    compiled.scope = {"products": products, "warehouses": warehouses, "weeks": weeks}
    return compiled


def compile_capacity_change(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    compiled = Compiled()
    data = resolver.data
    warehouses = _warehouses(rule, resolver)
    weeks = resolver.weeks(rule.weeks)
    for warehouse_id in warehouses:
        base = data["warehouses"][warehouse_id]["capacity"]
        for week in weeks:
            if rule.params.capacity is not None:
                capacity = rule.params.capacity
            else:
                capacity = math.floor(_changed(base, rule.params) + 1e-9)
            compiled.data_changes.setdefault("capacity", []).append(
                {"warehouse": warehouse_id, "week": week, "capacity": capacity}
            )
    compiled.scope = {"warehouses": warehouses, "weeks": weeks}
    return compiled


SHELF_LIFE_FIELDS = ("shelf_life", "shelf_life_days", "shelflife", "shelflifedays")


def compile_data_fact(rule: schema.Rule, resolver: resolve.Resolver) -> Compiled:
    """A correction of a descriptive value that other rules read: a supplier's country or a product's shelf life."""
    field = (rule.params.field or "").lower().replace(" ", "_").replace("-", "_")
    if not rule.params.new_value or (field != "country" and field not in SHELF_LIFE_FIELDS):
        raise RuleValueError(
            "I can record a corrected country of a supplier or shelf life of a product; other data facts have "
            "their own kinds."
        )
    compiled = Compiled()
    if field in SHELF_LIFE_FIELDS:
        days = _whole_days(rule.params.new_value)
        for name in rule.products.names:
            product_id = resolve.match_name(name, resolver.product_names(), "product")
            compiled.product_shelf_life[product_id] = days
        if not compiled.product_shelf_life:
            raise RuleValueError("A shelf-life correction needs the product name.")
        compiled.scope = {"products": sorted(compiled.product_shelf_life), "shelf_life_days": days}
        return compiled
    country = resolver.country(rule.params.new_value)
    for name in rule.suppliers.names:
        supplier_id = resolve.match_name(name, resolver.supplier_names(), "supplier")
        compiled.supplier_countries[supplier_id] = country
    if not compiled.supplier_countries:
        raise RuleValueError("A country correction needs the supplier name.")
    compiled.scope = {"suppliers": sorted(compiled.supplier_countries), "country": country}
    return compiled


def _whole_days(value: str) -> int:
    text = value.lower().replace(",", "").replace("days", "").replace("day", "").strip()
    try:
        days = float(text)
    except ValueError as error:
        raise RuleValueError(f"A shelf life must be a number of days, not {value!r}.") from error
    if days <= 0 or days != int(days):
        raise RuleValueError("A shelf life must be a positive whole number of days.")
    return int(days)


def _audit_findings(resolver: resolve.Resolver) -> list[data_audit.Finding]:
    return resolver.audit_findings


KINDS: dict[str, Kind] = {
    kind.name: kind
    for kind in [
        Kind(
            "min_stock",
            "Keep at least N days or N units of stock (safety stock), at the end (default) or start of each week.",
            "days | units | days_from (percent_of = share of the shelf life, default 100); at",
            compile_min_stock,
        ),
        Kind(
            "max_stock_on_arrival",
            "Never hold more than N days or units of stock: checked in each week in which a new order arrives.",
            "days | units | days_from (percent_of = share of the shelf life, default 100)",
            compile_max_stock_on_arrival,
        ),
        Kind(
            "order_limit",
            "Limit or block order lines (max_units, 0 = no orders) for suppliers/products/warehouses in some weeks; "
            "rhythms such as 'only every second week' block the other weeks; optional exception 'unless' low stock.",
            "max_units; unless",
            compile_order_limit,
        ),
        Kind(
            "sum_limit",
            "A limit on the total quantity, spend (euros) or number of orders of the selected order lines, "
            "optionally soft with a penalty per unit above the limit.",
            "measure, op, value, penalty, each (per week/month/supplier/product/warehouse)",
            compile_sum_limit,
        ),
        Kind(
            "order_size_min",
            "Each order to a supplier (all lines to one warehouse in one week) has at least N units in total.",
            "value",
            compile_order_size_min,
        ),
        Kind("line_multiple", "Each order line is a multiple of N units (pallets, cases).", "multiple", compile_line_multiple),
        Kind(
            "lost_sales_max",
            "At most N units of demand may be lost (0 = never run out) for the selected products/warehouses/weeks.",
            "value, each (per week/month/product/warehouse)",
            compile_lost_sales_max,
        ),
        Kind(
            "stock_value_max",
            "The stock value (units x lowest purchase price) in a warehouse at the end of a week is at most N euros.",
            "value",
            compile_stock_value_max,
        ),
        Kind(
            "warehouse_stock_min",
            "The total stock of a warehouse (all products together, or the selected products) at the end of each "
            "selected week is at least N units. For a minimum per product use min_stock.",
            "units",
            compile_warehouse_stock_min,
        ),
        Kind("total_cost_max", "The whole plan costs at most N euros.", "value", compile_total_cost_max),
        Kind(
            "extra_cost",
            "An extra cost that the data does not contain: amount in euros per order, per order line or per unit.",
            "amount, per",
            compile_extra_cost,
        ),
        Kind(
            "lane_add",
            "A supplier can deliver a product (new or changed supply lane) with price, lead time and minimum order.",
            "price, lead_time_weeks, min_order_quantity",
            compile_lane_add,
            True,
        ),
        Kind(
            "price_change",
            "A purchase price changes: new price or percent_change, optionally only for some order weeks.",
            "price | percent_change",
            compile_price_change,
            True,
        ),
        Kind("lead_time_change", "A lead time changes or is corrected.", "lead_time_weeks", compile_lead_time_change, True),
        Kind(
            "moq_change",
            "A minimum order quantity changes.",
            "min_order_quantity | percent_change",
            compile_moq_change,
            True,
        ),
        Kind(
            "demand_change",
            "The forecast demand changes for products/warehouses/weeks: new quantity, percent_change or percent_of.",
            "quantity | percent_change | percent_of",
            compile_demand_change,
            True,
        ),
        Kind(
            "capacity_change",
            "A warehouse capacity changes in some weeks: new capacity, percent_of (share available) or percent_change.",
            "capacity | percent_of | percent_change",
            compile_capacity_change,
            True,
        ),
        Kind(
            "data_fact",
            "A correction of a value that other rules depend on: a supplier's country (field 'country') or a "
            "product's shelf life in days (field 'shelf_life').",
            "field, new_value",
            compile_data_fact,
            True,
        ),
    ]
}


def get(kind_name: str) -> Kind:
    """Return a kind; raise RuleValueError for an unknown kind."""
    if kind_name not in KINDS:
        raise RuleValueError(f"Unknown rule kind {kind_name!r}.")
    return KINDS[kind_name]

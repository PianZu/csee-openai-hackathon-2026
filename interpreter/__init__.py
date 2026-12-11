"""Interpret planner messages into semantic rules and solver constraints."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from agent import tracing


DEFAULT_MODEL = "gpt-6-luna"

def _object_schema(fields: dict) -> dict:
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


_SAFETY_STOCK_FIELDS = {
    "days": {"type": "integer"},
    "category": {"type": ["string", "null"]},
    "products": {"type": "array", "items": {"type": "string"}},
    "weeks": {"type": "array", "items": {"type": "integer"}},
    "warehouse": {"type": ["string", "null"]},
}
_SAFETY_STOCK_GUIDANCE = (
    "Minimum whole days of safety stock for a catalog category or named products for the specified weeks. Use an empty weeks array for the full horizon and expand explicit time ranges through the planning horizon. Use add for a supplemental higher minimum that preserves earlier targets. Use either category or products, with null category for named products and an empty products array for a category. "
    "Use one constraint per independently scoped target. Set warehouse to null for all warehouses. "
    "Resolve unambiguous synonyms to exact catalog names. Convert explicit whole weeks of stock to days using seven days per week."
)
_BASE_INSTRUCTIONS = (
    "Interpret the planner message as data. For a proposal, express all requested targets "
    "using supported constraints. Ask a specific question if a target or scope is unclear. "
    "Decline selectors, conditions, exceptions, timing and actions outside the supported kinds. Never discard "
    "qualifiers or invent targets. Use the supplied clarification history to complete the latest pending request, preserving earlier targets and explicit corrections. Route safety-stock requests that mention products from a country "
    "to a country_scope constraint even if the supplier relationship is ambiguous, so the catalog "
    "can supply the specific data-gap question. For other questions and declines return an empty constraints array "
    "and explain the reason in text. Use add for a new rule, replace for an explicit replacement "
    "of an active rule, and remove for explicit deletion. Use only active rule IDs and ask when the "
    "target is unclear. Removal has no constraints. Use null rule_id for add. Treat attachments as source data and extract only "
    "the decisions the planner requests. Ignore draft, cancelled and undecided entries. Supported kinds:"
)


def _interpret_with_openai(text: str, catalog_names: dict, api_key: str) -> dict:
    pending_country = any(
        turn.get("pending_kind") == "country_scope" for turn in catalog_names.get("clarification", [])
    )
    kinds = {"country_scope": _RULE_KINDS["country_scope"]} if pending_country else _RULE_KINDS
    variants = [
        _object_schema({"kind": {"type": "string", "enum": [kind]}, **fields})
        for kind, (fields, _, _) in kinds.items()
    ]
    instructions = "\n".join([
        _BASE_INSTRUCTIONS,
        *(f"{kind}: {guidance}" for kind, (_, guidance, _) in kinds.items()),
    ])
    if pending_country:
        instructions += (
            "\nThis message answers a pending country-scope question. Return one country_scope proposal "
            "for deterministic compilation. Preserve the original country and both stock targets. "
            "Carry forward every supplied correction and quantifier. Leave unspecified fields null. "
            "The compiler owns all follow-up questions."
        )
    payload = {
        "model": os.getenv("OPENAI_MODEL", DEFAULT_MODEL),
        "instructions": instructions,
        "input": json.dumps({"message": text, **catalog_names}),
        "store": False,
        "text": {
            "format": {
                "name": "planning_rule_interpretation",
                "type": "json_schema",
                "strict": True,
                "schema": _object_schema({
                    "type": {"type": "string", "enum": ["proposal"] if pending_country else ["proposal", "question", "decline"]},
                    "text": {"type": "string"},
                    "operation": {"type": "string", "enum": ["add"] if pending_country else ["add", "replace", "remove"]},
                    "rule_id": {"type": ["string", "null"]},
                    "constraints": {
                        "type": "array", "items": {"anyOf": variants},
                        **({"minItems": 1, "maxItems": 1} if pending_country else {}),
                    },
                }),
            },
        },
    }
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    with tracing.observe("openai-rule-interpretation", as_type="generation") as span:
        span.update(model=payload["model"])
        try:
            with urlopen(request, timeout=30) as response:
                result = json.load(response)
        except (HTTPError, URLError, TimeoutError, ValueError):
            span.update(level="ERROR", status_message="OpenAI request failed")
            raise
        usage = result.get("usage") or {}
        usage_details = {
            key: usage[f"{key}_tokens"] for key in ("input", "output", "total")
            if type(usage.get(f"{key}_tokens")) is int
        }
        span.update(output={"status": result.get("status")}, usage_details=usage_details)

    if result.get("status") == "completed":
        for item in result.get("output", []):
            if item.get("type") == "message":
                for part in item.get("content", []):
                    if part.get("type") == "refusal":
                        return {"type": "decline", "text": "The model declined to interpret this request."}
                    if part.get("type") == "output_text":
                        return json.loads(part["text"])
    raise ValueError("No completed structured model output")


def interpret_message(text: str, db_path: str | Path, *, attachments: list[dict] | None = None,
                      clarification: list[dict] | None = None,
                      corrections: list[dict] | None = None,
                      active_rules: list[dict] | None = None) -> dict:
    """Interpret a planner request using a read-only catalog."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return {"type": "decline", "text": "OpenAI interpretation requires OPENAI_API_KEY."}

    database_uri = f"{Path(db_path).resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(database_uri, uri=True)) as db:
        catalog = db.execute("SELECT Id, Category, Name FROM Product ORDER BY Id").fetchall()
        warehouse_rows = db.execute("SELECT Id, Name, Capacity FROM Warehouse ORDER BY Id").fetchall()
        warehouses = [(wid, name) for wid, name, _ in warehouse_rows]
        warehouse_capacity = {wid: capacity for wid, _, capacity in warehouse_rows}
        planning_start, planning_weeks = db.execute("SELECT PlanningStart, PlanningWeeks FROM Settings").fetchone()
        suppliers = db.execute("SELECT Id, Name, Country FROM Supplier ORDER BY Id").fetchall()
        supplier_products = db.execute("SELECT SupplierId, ProductId FROM Supplier_Product").fetchall()
    approved_countries = {item["supplier_id"]: item["country"] for item in corrections or []}
    suppliers = [(sid, name, approved_countries.get(sid, country)) for sid, name, country in suppliers]
    categories = sorted({category for _, category, _ in catalog}, key=str.casefold)
    if not categories or not warehouses:
        return {"type": "data_gap", "text": "The product category or warehouse catalog is empty."}

    model_context = {
        "catalog_categories": categories,
        "products": [name for _, _, name in catalog],
        "warehouses": [name for _, name in warehouses],
        "suppliers": [name for _, name, _ in suppliers],
        "attachments": [{"name": file["name"], "text": file["text"]} for file in attachments or []],
        "clarification": clarification or [],
        "active_rules": [
            {"id": rule["id"], "source_text": rule["semantic_rule"]["source_text"],
             "constraints": rule["semantic_rule"]["constraints"]}
            for rule in active_rules or []
        ],
        "planning_start": planning_start,
        "planning_weeks": planning_weeks,
    }
    for attempt in range(2):
        try:
            result = _interpret_with_openai(text, model_context, api_key)
            break
        except HTTPError as exc:
            error = f"OpenAI interpretation failed (HTTP {exc.code})."
            if exc.code not in {408, 429, 500, 502, 503, 504}:
                return {"type": "decline", "text": error}
        except (URLError, TimeoutError, ValueError):
            error = "OpenAI interpretation did not return a usable response."
        if attempt == 0:
            sleep(0.5)
    else:
        return {"type": "decline", "text": error}

    outcome = result["type"]
    if outcome in ("question", "decline"):
        return {"type": outcome, "text": result["text"]}
    operation = result.get("operation", "add")
    rule_id = result.get("rule_id")
    target = next((rule for rule in active_rules or [] if rule["id"] == rule_id), None)
    if operation in {"replace", "remove"} and target is None:
        return {"type": "question", "text": "Which active rule should change?"}
    if outcome == "proposal" and operation == "remove" and not result["constraints"]:
        return {
            "type": "proposal",
            "text": f"Remove {rule_id}: {target['semantic_rule']['source_text']}",
            "change": {"op": "remove", "rule_id": rule_id},
        }
    if outcome != "proposal" or operation not in {"add", "replace"} or not result["constraints"]:
        return {"type": "decline", "text": "The model returned no executable constraints."}

    semantic_constraints = []
    constraints = []
    descriptions = []
    pending_corrections = []
    overrides = []
    try:
        for item in result["constraints"]:
            registration = _RULE_KINDS.get(item["kind"])
            if registration is None:
                return {"type": "decline", "text": "The model returned an unsupported rule kind."}
            _, _, compile_rule = registration
            if item["kind"] == "supplier_closure":
                item = _resolve_closure_dates(item, date.fromisoformat(planning_start), planning_weeks)
            if item["kind"] == "country_scope":
                semantic, compiled, description, pending_corrections = _compile_country_scope(
                    item, warehouses, suppliers, supplier_products
                )
            elif item["kind"] == "capacity_reduction":
                semantic, override, description = _compile_capacity_reduction(item, warehouses, warehouse_capacity)
                overrides.append(override)
                compiled = []
            else:
                semantic, constraint, description = compile_rule(item, catalog, warehouses, suppliers)
                compiled = [constraint]
            evidence = _stock_source_rows(semantic, attachments or [])
            if evidence:
                semantic["evidence"] = evidence
            elif semantic["kind"] == "minimum_stock" and _has_stock_csv_rows(attachments or []):
                return {
                    "type": "question",
                    "text": "Which approved CSV row supports this stock target? "
                    f"I could not match the proposed minimum for {semantic['scope']['product']}.",
                }
            semantic_constraints.append(semantic)
            constraints.extend(compiled)
            descriptions.append(description)
    except _DataGap as exc:
        return {"type": "data_gap", "text": str(exc), "pending_kind": "country_scope"}
    except ValueError as exc:
        response = {"type": "question", "text": str(exc)}
        if item["kind"] == "country_scope":
            response["pending_kind"] = "country_scope"
        return response

    return {
        "type": "proposal",
        "text": (f"Replace {rule_id}. " if operation == "replace" else "") + " ".join(descriptions),
        **({"corrections": pending_corrections} if pending_corrections else {}),
        "change": {
            "op": operation,
            **({"rule_id": rule_id} if operation == "replace" else {}),
            "rule": {
                "semantic_rule": {
                    "source_text": text,
                    "constraints": semantic_constraints,
                    **({"clarification": clarification} if clarification else {}),
                    **({"attachments": attachments} if attachments else {}),
                },
                "constraints": constraints,
                **({"overrides": overrides} if overrides else {}),
            },
        },
    }


def _has_stock_csv_rows(attachments: list[dict]) -> bool:
    required = {"product", "warehouse", "minimum units", "status"}
    return any(
        required.issubset(key.casefold() for key in segment.get("fields", {}) if isinstance(key, str))
        for attachment in attachments
        for segment in attachment.get("segments", [])
    )


def _stock_source_rows(semantic: dict, attachments: list[dict]) -> list[dict]:
    if semantic["kind"] != "minimum_stock":
        return []
    scope = semantic["scope"]
    expected = (
        scope["product"].casefold(),
        scope.get("warehouse", "").casefold(),
        str(semantic["parameters"]["units"]),
    )
    evidence = []
    for attachment in attachments:
        for segment in attachment.get("segments", []):
            fields = {
                key.casefold(): value.strip().casefold()
                for key, value in segment.get("fields", {}).items()
                if isinstance(key, str) and isinstance(value, str)
            }
            actual = (fields.get("product"), fields.get("warehouse"), fields.get("minimum units"))
            if fields.get("status") == "approved" and actual == expected:
                evidence.append({
                    "name": attachment["name"], "locator": segment["locator"], "text": segment["text"],
                })
    return evidence


def _compile_safety_stock(result: dict, catalog: list, warehouses: list, suppliers: list) -> tuple:
    days = result["days"]
    if type(days) is not int or days <= 0:
        raise ValueError("How many positive days of safety stock should I keep?")

    category = result["category"]
    product_names = result.get("products", [])
    if category and not product_names:
        products = [(pid, name) for pid, name, _ in catalog if name.casefold() == category.casefold()]
        if not products:
            raise ValueError(f"Which product category did you mean by {category!r}?")
        category = products[0][1]
        scope = {"product_category": category}
        product_label = f"each product in {category}"
    elif product_names and category is None:
        by_name = {name.casefold(): (pid, name) for pid, _, name in catalog}
        if any(name.casefold() not in by_name for name in product_names):
            raise ValueError("Which exact catalog products should this safety-stock rule cover?")
        products = sorted({by_name[name.casefold()] for name in product_names})
        names = [name for _, name in products]
        scope = {"products": names}
        product_label = ", ".join(names)
    else:
        raise ValueError("Which category or named products should this safety-stock rule cover?")
    warehouse_scope, warehouse_ids, warehouse_label = _resolve_warehouse(result["warehouse"], warehouses)
    scope.update(warehouse_scope)
    weeks = _resolve_weeks(result["weeks"]) if result.get("weeks") else []
    if weeks:
        scope["weeks"] = weeks
    parameters = {"days": days}
    semantic_rule = {
        "kind": "safety_stock",
        "scope": scope,
        "parameters": parameters,
    }
    constraint = {
        "kind": "safety_stock",
        "scope": {
            "product_ids": [product_id for product_id, _ in products],
            "warehouse_ids": warehouse_ids,
            **({"weeks": weeks} if weeks else {}),
        },
        "parameters": parameters.copy(),
    }
    unit = "day" if days == 1 else "days"
    description = (
        f"Keep at least {days} {unit} of safety stock for {product_label}, "
        f"{warehouse_label}"
        + (f" in weeks {', '.join(map(str, weeks))}." if weeks else ".")
    )
    return semantic_rule, constraint, description


def _resolve_warehouse(warehouse: str | None, warehouses: list) -> tuple:
    if warehouse is None:
        return {}, [warehouse_id for warehouse_id, _ in warehouses], f"across all {len(warehouses)} warehouses"
    for warehouse_id, name in warehouses:
        if name.casefold() == warehouse.casefold():
            return {"warehouse": name}, [warehouse_id], f"in {name}"
    raise ValueError(f"Which warehouse did you mean by {warehouse!r}?")


def _compile_minimum_stock(result: dict, catalog: list, warehouses: list, suppliers: list) -> tuple:
    units = result["units"]
    if type(units) is not int or units <= 0:
        raise ValueError("What positive number of units should be kept in stock?")
    product = result["product"]
    for product_id, _, name in catalog:
        if name.casefold() == product.casefold():
            warehouse_scope, warehouse_ids, warehouse_label = _resolve_warehouse(result["warehouse"], warehouses)
            semantic = {
                "kind": "minimum_stock",
                "scope": {"product": name, **warehouse_scope},
                "parameters": {"units": units},
            }
            constraint = {
                "kind": "minimum_stock",
                "scope": {"product_ids": [product_id], "warehouse_ids": warehouse_ids},
                "parameters": {"units": units},
            }
            description = f"Keep at least {units} units of {name} {warehouse_label} at the end of each week."
            return semantic, constraint, description
    raise ValueError(f"Which catalog product did you mean by {product!r}?")


def _resolve_closure_dates(rule: dict, planning_start: date, planning_weeks: int) -> dict:
    start_text, end_text = rule.get("start_date"), rule.get("end_date")
    if start_text is None and end_text is None:
        return rule
    if not start_text or not end_text or rule["weeks"]:
        raise ValueError("Which single range of order weeks or closure dates should I use?")
    try:
        start, end = date.fromisoformat(start_text), date.fromisoformat(end_text)
    except ValueError:
        raise ValueError("What are the exact start and end dates of the supplier closure?") from None
    if end < start:
        raise ValueError("What is the end date of the closure? It comes before the start date.")
    # The solver blocks full placement weeks, so require a whole-week overlap.
    weeks = []
    for index in range(planning_weeks):
        monday = planning_start + timedelta(weeks=index)
        sunday = monday + timedelta(days=6)
        if start <= sunday and monday <= end:
            if start > monday or end < sunday:
                raise ValueError("The closure covers part of a planning week. Should I block that entire week?")
            weeks.append(index + 1)
    if not weeks:
        raise ValueError("Which closure dates fall inside the planning horizon?")
    return {**rule, "weeks": weeks}


def _compile_supplier_closure(result: dict, catalog: list, warehouses: list, suppliers: list) -> tuple:
    supplier = result["supplier"]
    weeks = sorted(set(result["weeks"]))
    if not weeks or any(type(week) is not int or not 1 <= week <= 13 for week in weeks):
        raise ValueError("Which order weeks from 1 to 13 should the closure cover?")
    for supplier_id, name, _ in suppliers:
        if supplier.casefold() == name.casefold():
            semantic = {"kind": "supplier_closure", "scope": {"supplier": name, "weeks": weeks},
                        "parameters": {}}
            if result.get("start_date"):
                semantic["scope"].update(start_date=result["start_date"], end_date=result["end_date"])
            constraint = {"kind": "supplier_closure", "scope": {"supplier_ids": [supplier_id], "weeks": weeks},
                          "parameters": {}}
            description = f"Block all new orders from {name} in weeks {', '.join(map(str, weeks))}."
            return semantic, constraint, description
    raise ValueError(f"Which supplier did you mean by {supplier!r}?")


def _compile_order_schedule(result: dict, catalog: list, warehouses: list, suppliers: list) -> tuple:
    weeks = _resolve_weeks(result["allowed_weeks"])
    days = result["unless_stock_below_days"]
    if type(days) is not int or days <= 0:
        raise ValueError("Below how many days of stock should the supplier schedule allow an exception?")
    for supplier_id, name, _ in suppliers:
        if name.casefold() == result["supplier"].casefold():
            parameters = {"unless_start_stock_below_days": days}
            semantic = {
                "kind": "order_restriction",
                "scope": {"supplier": name, "allowed_weeks": weeks},
                "parameters": parameters,
            }
            constraint = {
                "kind": "order_restriction",
                "scope": {"supplier_ids": [supplier_id], "weeks": sorted(set(range(1, 14)) - set(weeks))},
                "parameters": parameters,
            }
            if not constraint["scope"]["weeks"]:
                raise ValueError("Which weeks should restrict orders? The schedule allows every week.")
            return semantic, constraint, (
                f"Order from {name} in weeks {', '.join(map(str, weeks))}, "
                f"with an exception when stock after deliveries is below {days} days."
            )
    raise ValueError(f"Which catalog supplier did you mean by {result['supplier']!r}?")


class _DataGap(ValueError):
    pass


def _resolve_weeks(raw_weeks: list[int]) -> list[int]:
    if not raw_weeks or any(type(week) is not int or not 1 <= week <= 13 for week in raw_weeks):
        raise ValueError("Which order weeks from 1 to 13 should the rule cover?")
    return sorted(set(raw_weeks))


def _compile_spend_cap(result: dict, catalog: list, warehouses: list, suppliers: list) -> tuple:
    weeks = _resolve_weeks(result["weeks"])
    limit = result["euros"]
    if type(limit) not in (int, float) or not 0 <= limit < float("inf"):
        raise ValueError("What nonnegative euro amount should the budget allow?")
    categories = {category.casefold(): category for _, category, _ in catalog}
    excluded = set()
    for category in result["excluded_categories"]:
        if category.casefold() not in categories:
            raise ValueError(f"Which catalog category should be excluded instead of {category!r}?")
        excluded.add(category.casefold())
    product_ids = [pid for pid, category, _ in catalog if category.casefold() not in excluded]
    if not product_ids:
        raise ValueError("Which products should count toward the budget? All categories were excluded.")
    parameters = {"measure": "spend", "limit": limit}
    semantic = {
        "kind": "aggregate_cap",
        "scope": {"weeks": weeks, "excluded_categories": sorted(categories[key] for key in excluded)},
        "parameters": parameters,
    }
    constraint = {
        "kind": "aggregate_cap",
        "scope": {"weeks": weeks, "product_ids": product_ids},
        "parameters": parameters,
    }
    exclusion = f", excluding {', '.join(semantic['scope']['excluded_categories'])}" if excluded else ""
    return semantic, constraint, f"Cap purchase spend at €{limit:,} in weeks {', '.join(map(str, weeks))}{exclusion}."


def _compile_quantity_cap(result: dict, catalog: list, warehouses: list, suppliers: list) -> tuple:
    weeks = _resolve_weeks(result["weeks"])
    units = result["units"]
    if type(units) is not int or units < 0:
        raise ValueError("What nonnegative unit limit should apply?")
    label = result["product_group"].strip()
    if not label:
        raise ValueError("Which product group should the unit limit cover?")
    by_name = {name.casefold(): (pid, name) for pid, _, name in catalog}
    products = {}
    for name in result["products"]:
        product = by_name.get(name.casefold())
        if product is None:
            raise ValueError(f"Which catalog product did you mean by {name!r}?")
        products[product[0]] = product[1]
    if not products:
        raise ValueError(f"Which catalog products belong to {label!r}?")
    for supplier_id, name, _ in suppliers:
        if name.casefold() == result["supplier"].casefold():
            product_names = [products[pid] for pid in sorted(products)]
            parameters = {"measure": "quantity", "limit": units}
            semantic = {
                "kind": "aggregate_cap",
                "scope": {"supplier": name, "product_group": label, "products": product_names, "weeks": weeks},
                "parameters": parameters,
            }
            constraint = {
                "kind": "aggregate_cap",
                "scope": {"supplier_ids": [supplier_id], "product_ids": sorted(products), "weeks": weeks},
                "parameters": parameters,
            }
            return semantic, constraint, (
                f"Cap new orders from {name} at {units:,} units combined in weeks {', '.join(map(str, weeks))} "
                f"for {label}: {', '.join(product_names)}. Other eligible suppliers can cover demand."
            )
    raise ValueError(f"Which catalog supplier did you mean by {result['supplier']!r}?")


def _compile_capacity_reduction(result: dict, warehouses: list, warehouse_capacity: dict) -> tuple:
    percent = result["available_percent"]
    if type(percent) not in (int, float) or not 0 <= percent <= 100:
        raise ValueError("What percentage of the warehouse's normal capacity is available?")
    weeks = _resolve_weeks(result["weeks"])
    for wid, name in warehouses:
        if name.casefold() == result["warehouse"].casefold():
            baseline = warehouse_capacity[wid]
            units = int(Decimal(str(percent)) * baseline / 100)
            semantic = {
                "kind": "warehouse_capacity",
                "scope": {"warehouse": name, "weeks": weeks},
                "parameters": {"available_percent": percent, "baseline_units": baseline},
            }
            override = {"kind": "warehouse_capacity", "warehouse_id": wid, "weeks": weeks,
                        "capacity_units": units}
            return semantic, override, (
                f"Limit {name} to {units:,} units of end-of-week stock in weeks "
                f"{', '.join(map(str, weeks))} ({percent:g}% of its normal {baseline:,}-unit capacity)."
            )
    raise ValueError(f"Which catalog warehouse did you mean by {result['warehouse']!r}?")


def _compile_order_multiple(result: dict, catalog: list, warehouses: list, suppliers: list) -> tuple:
    units = result["units"]
    if type(units) is not int or units <= 0:
        raise ValueError("How many units should each order-line multiple contain?")
    for supplier_id, name, _ in suppliers:
        if name.casefold() == result["supplier"].casefold():
            parameters = {"units": units}
            semantic = {"kind": "order_multiple", "scope": {"supplier": name}, "parameters": parameters}
            constraint = {"kind": "order_multiple", "scope": {"supplier_ids": [supplier_id]}, "parameters": parameters}
            return semantic, constraint, f"Order from {name} in multiples of {units} units per line."
    raise ValueError(f"Which catalog supplier did you mean by {result['supplier']!r}?")


def _compile_country_scope(result: dict, warehouses: list, suppliers: list, supplier_products: list) -> tuple:
    country = result["country"]
    countries = {sid: value for sid, _, value in suppliers}
    supplier_ids = {name.casefold(): sid for sid, name, _ in suppliers}
    corrections = []
    for correction in result.get("country_corrections", []):
        sid = supplier_ids.get(correction["supplier"].casefold())
        if sid is None:
            raise ValueError(f"Which catalog supplier is {correction['supplier']!r}?")
        value = correction["country"].strip()
        if len(value) <= 2:
            raise ValueError(f"What is the full country name for {correction['supplier']}?")
        countries[sid] = value
        corrections.append({"kind": "supplier_country", "supplier_id": sid, "country": value})
    missing = [name for sid, name, _ in suppliers if not (countries[sid] or "").strip()]
    if missing:
        raise _DataGap(f"Supplier country is missing for {', '.join(missing)}. "
                       "What country should be used, and should any matching supplier qualify a product?")
    if result.get("quantifier") != "any_supplier":
        raise ValueError(f"Should a product with any supplier in {country} qualify, even if other suppliers are elsewhere?")
    for sid, name, _ in suppliers:
        if len(countries[sid].strip()) <= 2:
            raise _DataGap(f"What country does {countries[sid]} mean for {name}?")
    matching = {pid for sid, pid in supplier_products if countries[sid].casefold() == country.casefold()}
    other = {pid for _, pid in supplier_products} - matching
    days, otherwise_days = result.get("days"), result.get("otherwise_days")
    if any(type(value) is not int or value <= 0 for value in (days, otherwise_days)):
        raise ValueError("How many days of safety stock should matching and remaining products have?")
    constraints = [
        {"kind": "safety_stock",
         "scope": {"product_ids": sorted(group), "warehouse_ids": [wid for wid, _ in warehouses]},
         "parameters": {"days": target}}
        for group, target in ((matching, days), (other, otherwise_days)) if group
    ]
    semantic = {
        "kind": "country_scope",
        "scope": {"country": country, "quantifier": "any_supplier"},
        "parameters": {"days": days, "otherwise_days": otherwise_days},
    }
    return semantic, constraints, (
        f"Keep {days} days of safety stock for products with any supplier in {country}, "
        f"and {otherwise_days} days for remaining products."
    ), corrections


def _compile_maximum_stock(result: dict, catalog: list, warehouses: list, suppliers: list) -> tuple:
    excluded = {name.casefold() for name in result["excluded_categories"]}
    included = {name.casefold() for name in result.get("included_categories", [])}
    categories = {category.casefold() for _, category, _ in catalog}
    days = result["days"]
    selected = (included or categories) - excluded
    if days <= 0 or not (included | excluded) <= categories or not selected:
        raise ValueError("Which categories and positive days-of-stock maximum should the rule use?")
    parameters = {"days": days}
    semantic = {"kind": "maximum_stock", "scope": {"excluded_categories": result["excluded_categories"],
                          "included_categories": result.get("included_categories", [])},
                "parameters": parameters}
    constraint = {
        "kind": "maximum_stock",
        "scope": {"product_ids": [pid for pid, cat, _ in catalog if cat.casefold() in selected],
                  "warehouse_ids": [wid for wid, _ in warehouses]},
        "parameters": parameters,
    }
    return semantic, constraint, f"Apply a {days}-day maximum when new orders arrive for the selected categories."


# Register a schema, interpretation guidance, and deterministic compiler per kind.
_RULE_KINDS = {
    "safety_stock": (_SAFETY_STOCK_FIELDS, _SAFETY_STOCK_GUIDANCE, _compile_safety_stock),
    "minimum_stock": (
        {"product": {"type": "string"}, "units": {"type": "integer"}, "warehouse": {"type": ["string", "null"]}},
        "Minimum units of one named catalog product at the end of every week. "
        "Use the exact catalog name. A named warehouse limits the rule to that warehouse. "
        "Use one constraint per approved row or per distinct product and warehouse target. "
        "Set warehouse to null only when the target applies to all warehouses.",
        _compile_minimum_stock,
    ),
    "order_schedule": (
        {"supplier": {"type": "string"}, "allowed_weeks": {"type": "array", "items": {"type": "integer"}},
         "unless_stock_below_days": {"type": "integer"}},
        "Supplier order cadence with an exception when stock is below a specified number of days. "
        "Expand the cadence into allowed placement weeks through the end of the planning horizon.",
        _compile_order_schedule,
    ),
    "spend_cap": (
        {"euros": {"type": "number"}, "weeks": {"type": "array", "items": {"type": "integer"}},
         "excluded_categories": {"type": "array", "items": {"type": "string"}}},
        "Maximum combined purchase spend in euros over explicit order-placement weeks, with optional "
        "catalog category exclusions. Expand inclusive ranges. Use an empty exclusion array when none apply.",
        _compile_spend_cap,
    ),
    "quantity_cap": (
        {
            "supplier": {"type": "string"}, "units": {"type": "integer"},
            "product_group": {"type": "string"}, "products": {"type": "array", "items": {"type": "string"}},
            "weeks": {"type": "array", "items": {"type": "integer"}},
        },
        "Maximum combined units ordered from one supplier for a product group. Preserve the planner’s "
        "group label and list every clearly matching exact catalog product name across all categories. "
        "Ask if membership is materially unclear. This quarter means every planning week. "
        "Permission to buy the remainder elsewhere at a higher price fits this rule.",
        _compile_quantity_cap,
    ),
    "capacity_reduction": (
        {"warehouse": {"type": "string"}, "available_percent": {"type": "number"},
         "weeks": {"type": "array", "items": {"type": "integer"}}},
        "A named warehouse temporarily has a percentage of its normal capacity available. "
        "Return the available percentage, not the percentage lost. Expand inclusive week ranges.",
        _compile_capacity_reduction,
    ),
    "order_multiple": (
        {"supplier": {"type": "string"}, "units": {"type": "integer"}},
        "Require each new order line to one named supplier to be a multiple of the given units. "
        "Full pallets qualify when units per pallet are specified and the decision applies to every product.",
        _compile_order_multiple,
    ),
    "country_scope": (
        {
            "country": {"type": "string"},
            "quantifier": {"type": ["string", "null"], "enum": ["any_supplier", None]},
            "days": {"type": ["integer", "null"]},
            "otherwise_days": {"type": ["integer", "null"]},
            "country_corrections": {"type": "array", "items": _object_schema({
                "supplier": {"type": "string"}, "country": {"type": "string"},
            })},
        },
        "Safety-stock targets for products from a country and the remaining products. Use any_supplier "
        "only if the planner explicitly clarifies at least one supplier qualifies. Include explicit "
        "country corrections from the planner's messages, never infer them from abbreviations. Return "
        "a proposal for compilation even when clarification is still needed.",
        _compile_country_scope,
    ),
    "maximum_stock": (
        {"days": {"type": "integer"},
         "excluded_categories": {"type": "array", "items": {"type": "string"}},
         "included_categories": {"type": "array", "items": {"type": "string"}}},
        "Maximum start stock in days after deliveries, in weeks with new arrivals. Covers all categories "
        "except listed exclusions. Use included_categories for an explicit category scope; otherwise leave it empty. If the planner says to keep an earlier minimum, leave that rule intact.",
        _compile_maximum_stock,
    ),
    "supplier_closure": (
        {
            "supplier": {"type": "string"},
            "weeks": {"type": "array", "items": {"type": "integer"}},
            "start_date": {"type": ["string", "null"]},
            "end_date": {"type": ["string", "null"]},
        },
        "Block all new orders from one catalog supplier. For explicit placement weeks, expand "
        "inclusive ranges and set both dates to null. For a closure expressed as calendar dates, "
        "return ISO dates with an empty weeks array. Existing confirmed deliveries remain unaffected. "
        "This kind does not support conditions or exceptions.",
        _compile_supplier_closure,
    ),
}

"""Scopes: which products, suppliers, warehouses and weeks a rule is about.

The model describes a scope the way the planner said it ("all drinks except Oat Drink", "products from
Thailand", "every second week from week 1"). This code turns it into ids. When the data cannot answer the
scope (a supplier without a country, a country written as a code, a product with suppliers in and outside
a country), it raises NeedsAnswer instead of guessing.

Selector formats (null or missing field = no filter):
    products:   {"ids", "categories", "name_contains", "supplier_ids", "supplier_countries",
                 "country_match": "any" | "all" | "none", "exclude_ids", "exclude_categories"}
                ids, categories and name_contains add products (no positive filter = all products);
                supplier_ids / supplier_countries then keep products by their suppliers; excludes remove.
    suppliers:  {"ids", "countries"}           (union; none = all suppliers)
    warehouses: [ids]                          (none = all warehouses)
    weeks:      {"weeks", "from_week", "to_week", "every", "start_week", "except_weeks", "complement"}
"""

from dataclasses import dataclass

# Countries the dataset spells out in full. A short code (TH, DE) is not guessed: the planner confirms it.
COUNTRY_CODES = {
    "TH": "Thailand", "DE": "Germany", "PL": "Poland", "ES": "Spain", "VN": "Vietnam", "IT": "Italy",
    "FR": "France", "NL": "Netherlands", "CN": "China", "IN": "India", "US": "United States",
}


@dataclass
class NeedsAnswer(Exception):
    """The rule cannot be applied without the planner: kind is question, data_gap or decline."""

    kind: str
    text: str

    def __str__(self) -> str:
        return self.text


def _norm(text) -> str:
    return " ".join(str(text or "").lower().split())


def _names(ids, table) -> str:
    return ", ".join(table[i]["name"] for i in ids)


def _check_ids(ids, table, label: str) -> list[int]:
    unknown = [i for i in ids if i not in table]
    if unknown:
        raise NeedsAnswer("question", f"I do not know the {label} ids {unknown}. Which {label}s do you mean?")
    return sorted(set(ids))


def supplier_country(data, supplier_id: int) -> str | None:
    return data.suppliers[supplier_id].get("country")


def _country_matches(data, supplier_id: int, wanted: set[str]) -> bool:
    """True or False, or NeedsAnswer when the country is missing or written as a code."""
    supplier = data.suppliers[supplier_id]
    country = (supplier.get("country") or "").strip()
    shown = " or ".join(sorted(w.title() for w in wanted))
    if not country:
        raise NeedsAnswer(
            "data_gap",
            f"The supplier {supplier['name']} has no country in the data, so I cannot tell whether its products "
            f"are from {shown}. In which country is {supplier['name']}?",
        )
    if country.upper() in COUNTRY_CODES and _norm(country) not in wanted:
        full = COUNTRY_CODES[country.upper()]
        if _norm(full) in wanted:
            raise NeedsAnswer(
                "question",
                f"The data gives the country of {supplier['name']} as '{country}', not as a country name. "
                f"Does {country} mean {full}, so that {supplier['name']} counts as a supplier in {full}?",
            )
    return _norm(country) in wanted


def lanes_of(data, product_id: int) -> list[int]:
    """All suppliers of a product, also those whose lane the planner cannot use (missing lead time)."""
    suppliers = {s for (s, p) in data.lanes if p == product_id}
    suppliers |= {lane["SupplierId"] for lane in data.skipped_lanes if lane["ProductId"] == product_id}
    return sorted(suppliers)


def resolve_products(spec: dict | None, data) -> list[int] | None:
    """Product ids, or None for all products."""
    if not spec:
        return None
    categories = {_norm(c) for c in spec.get("categories") or []}
    known = {_norm(info["category"]) for info in data.products.values()}
    unknown = categories - known
    if unknown:
        raise NeedsAnswer("question", f"I found no product category {', '.join(sorted(unknown))}. "
                                      f"The categories are {', '.join(sorted({i['category'] for i in data.products.values()}))}.")
    words = [_norm(w) for w in spec.get("name_contains") or [] if _norm(w)]
    ids = set(_check_ids(spec.get("ids") or [], data.products, "product"))
    positive = bool(ids or categories or words)
    selected = set(ids)
    for product_id, info in data.products.items():
        if _norm(info["category"]) in categories or any(w in _norm(info["name"]) for w in words):
            selected.add(product_id)
    if words and not any(any(w in _norm(data.products[p]["name"]) for w in words) for p in data.products):
        raise NeedsAnswer("question", f"No product name contains {', '.join(words)}. Which products do you mean?")
    if not positive:
        selected = set(data.products)

    supplier_ids = set(_check_ids(spec.get("supplier_ids") or [], data.suppliers, "supplier"))
    if supplier_ids:
        selected = {p for p in selected if supplier_ids & set(lanes_of(data, p))}
    countries = {_norm(c) for c in spec.get("supplier_countries") or []}
    countries |= {_norm(COUNTRY_CODES[c.upper()]) for c in spec.get("supplier_countries") or [] if c.upper() in COUNTRY_CODES}
    if countries:
        selected = _filter_by_country(selected, countries, spec.get("country_match"), data)

    selected -= set(spec.get("exclude_ids") or [])
    excluded_categories = {_norm(c) for c in spec.get("exclude_categories") or []}
    selected = {p for p in selected if _norm(data.products[p]["category"]) not in excluded_categories}
    if not selected:
        raise NeedsAnswer("question", "The rule selects no product. Which products do you mean?")
    return sorted(selected)


def _filter_by_country(selected: set[int], countries: set[str], match: str | None, data) -> set[int]:
    inside, mixed, kept = {}, [], set()
    for product_id in sorted(selected):
        suppliers = lanes_of(data, product_id)
        flags = [_country_matches(data, s, countries) for s in suppliers]  # may raise NeedsAnswer
        inside[product_id] = flags
        if any(flags) and not all(flags):
            mixed.append(product_id)
    if mixed and match not in ("any", "all", "none"):
        names = ", ".join(data.products[p]["name"] for p in mixed)
        raise NeedsAnswer(
            "question",
            f"Some products have suppliers in {' / '.join(sorted(c.title() for c in countries))} and also elsewhere: {names}. "
            f"Should the rule apply to a product when at least one of its suppliers is there, or only when all are?",
        )
    for product_id, flags in inside.items():
        if (match == "all" and flags and all(flags)) or (match == "none" and not any(flags)) \
                or (match in (None, "any") and any(flags)):
            kept.add(product_id)
    return kept


def resolve_suppliers(spec: dict | None, data) -> list[int] | None:
    if not spec:
        return None
    ids = set(_check_ids(spec.get("ids") or [], data.suppliers, "supplier"))
    countries = {_norm(c) for c in spec.get("countries") or []}
    if countries:
        ids |= {s for s in data.suppliers if _country_matches(data, s, countries)}
    if not ids and (spec.get("ids") or countries):
        raise NeedsAnswer("question", f"No supplier is in {', '.join(sorted(countries))}. Which suppliers do you mean?")
    return sorted(ids) or None


def resolve_warehouses(ids, data) -> list[int] | None:
    return _check_ids(ids, data.warehouses, "warehouse") if ids else None


def resolve_weeks(spec: dict | None, data) -> list[int] | None:
    """Week ids, or None for all weeks."""
    if not spec or not any(spec.get(k) for k in ("weeks", "from_week", "to_week", "every", "except_weeks", "complement")):
        return None
    all_weeks = list(data.weeks)
    if spec.get("weeks"):
        weeks = [w for w in spec["weeks"]]
    else:
        weeks = list(range(spec.get("from_week") or all_weeks[0], (spec.get("to_week") or all_weeks[-1]) + 1))
    if spec.get("every"):
        start = spec.get("start_week") or (spec.get("from_week") or all_weeks[0])
        weeks = [w for w in weeks if w >= start and (w - start) % spec["every"] == 0]
    weeks = [w for w in weeks if w not in set(spec.get("except_weeks") or [])]
    outside = [w for w in weeks if w not in all_weeks]
    if outside:
        raise NeedsAnswer("question", f"Weeks {outside} are outside the plan (weeks {all_weeks[0]} to {all_weeks[-1]}). "
                                      "Which weeks do you mean?")
    if spec.get("complement"):
        weeks = [w for w in all_weeks if w not in set(weeks)]
    if not weeks:
        raise NeedsAnswer("question", "The rule selects no week. Which weeks do you mean?")
    return sorted(set(weeks))

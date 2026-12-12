"""Step 1 of bonus track B: decide which news items are a risk for the purchase plan.

Same split as the core: code finds what a news item mentions from our data (products,
categories, suppliers, supplier countries, customers, warehouses, years). One structured model
call judges whether the item matters for this plan and why. Code then checks the judgement:
every product and supplier must exist, the quoted sentence must be in the text, and an effect
that starts after the plan ends cannot "affect the plan".
"""

import dataclasses
import datetime
import json
import re
from typing import Literal

import pydantic

from app import data_audit, ingest, llm, understand
from app.signals.sources import News

PROMPT_VERSION = "signal-assess-v2"
SIZE = re.compile(r"\s+(\d[\d.,]*\s*(g|kg|ml|l)|\d+-pack)$", re.IGNORECASE)
Relevance = Literal["affects_plan", "watch", "not_relevant"]
Effect = Literal[
    "less_quantity",
    "higher_price",
    "lower_price",
    "longer_lead_time",
    "supplier_closed",
    "more_demand",
    "less_demand",
    "other",
]


# What a news item mentions (code) ------------------------------------------------------------


class Mention(pydantic.BaseModel):
    id: int | None = None
    name: str
    how: str


class Matches(pydantic.BaseModel):
    products: list[Mention] = []
    categories: list[str] = []
    suppliers: list[Mention] = []
    countries: list[Mention] = pydantic.Field(
        default_factory=list, description="Countries named in the text, with the supplier from there (if any)."
    )
    customers: list[str] = []
    warehouses: list[str] = []
    years: list[int] = []

    def empty(self) -> bool:
        return not (self.products or self.categories or self.suppliers or self.countries)


def product_phrase(name: str) -> str:
    """The product name without its pack size: 'Coconut Water 500 ml' -> 'Coconut Water'."""
    phrase = name
    while SIZE.search(phrase):
        phrase = SIZE.sub("", phrase)
    return phrase.strip()


def _found(words: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(words)}(s|es)?\b", text, re.IGNORECASE) is not None


def supplier_country(supplier: dict) -> str | None:
    """The supplier's country as an official name; an ISO code counts as its likely meaning."""
    value = supplier.get("country")
    if not value:
        return None
    return data_audit.canonical_country(value) or data_audit.code_hint(value) or None


def match(text: str, data: dict, customers: list[dict]) -> Matches:
    """Everything from our data that the text names. Candidates only: the model judges them."""
    found = Matches()
    for product_id, product in sorted(data["products"].items()):
        phrase = product_phrase(product["name"])
        words = phrase.split()
        if _found(phrase, text):
            found.products.append(Mention(id=product_id, name=product["name"], how=f"name '{phrase}'"))
        elif len(words) > 1 and len(words[0]) >= 4 and _found(words[0], text):
            found.products.append(Mention(id=product_id, name=product["name"], how=f"word '{words[0]}'"))
    found.categories = sorted({p["category"] for p in data["products"].values() if _found(p["category"], text)})
    for supplier_id, supplier in sorted(data["suppliers"].items()):
        first = supplier["name"].split()[0]
        if _found(supplier["name"], text) or _found(first, text):
            found.suppliers.append(Mention(id=supplier_id, name=supplier["name"], how="name"))
    seen = set()
    for alias, country in sorted(data_audit.country_index().items()):
        if len(alias) > 3 and country not in seen and _found(alias, text):
            seen.add(country)
            from_there = [
                Mention(id=supplier_id, name=supplier["name"], how=f"supplier in {country}")
                for supplier_id, supplier in sorted(data["suppliers"].items())
                if supplier_country(supplier) == country
            ]
            found.countries += from_there or [Mention(name=country, how="no supplier of ours")]
    found.customers = [customer["name"] for customer in customers if _found(customer["name"], text)]
    found.warehouses = [w["name"] for w in data["warehouses"].values() if _found(w["name"], text)]
    found.years = sorted({int(year) for year in re.findall(r"\b(20\d\d)\b", text)})
    return found


# The model's judgement ---------------------------------------------------------------------


class Reading(pydantic.BaseModel):
    """The model's judgement of one news item."""

    model_config = pydantic.ConfigDict(extra="forbid")
    relevance: Relevance = pydantic.Field(
        description=(
            "affects_plan: the item can change what or when the company should buy in the plan weeks (quantities, "
            "prices, lead times, closures, demand of its products or suppliers). watch: it concerns the company's "
            "products, suppliers or customers, but its effect lies outside the plan weeks or is too vague to act on. "
            "not_relevant: nothing in it concerns this company's purchasing."
        )
    )
    reason: str = pydantic.Field(description="Two or three plain sentences for the planner: why, naming the products, suppliers and dates.")
    products: list[str] = pydantic.Field(description="Exact product names from the catalog that the item affects.")
    suppliers: list[str] = pydantic.Field(
        description="Exact supplier names from the catalog that the item hits directly (region, raw material, plant)."
    )
    alternatives: list[str] = pydantic.Field(
        description="Exact supplier names from the catalog that are not hit and may help (they sell the products or are elsewhere)."
    )
    effects: list[Effect]
    from_date: str | None = pydantic.Field(description="ISO date from which the effect starts, if the text says it.")
    to_date: str | None = pydantic.Field(description="ISO date on which the effect ends, if the text says it.")
    quote: str = pydantic.Field(description="The sentence of the news item that matters most, copied exactly.")


INSTRUCTIONS = """You are Agnes, an AI supply chain manager. You read a news item and decide whether it is a risk
for this company's purchase plan. The catalog lists the company's products, suppliers (with their country),
warehouses, customers and the plan weeks.

Rules:
- Judge the effect on purchasing only: quantities that suppliers can deliver, purchase prices, lead times,
  supplier closures, or the demand for the company's products. General economic news, news about other
  industries and a customer's marketing do not change the purchase plan.
- A product, supplier, country or customer name in the text is a hint, not proof. Use the candidates that
  code found in the text, and judge whether the item really concerns them.
- Name only products and suppliers exactly as written in the catalog. Do not invent products the company
  does not sell. If an item concerns all products alike, leave `products` empty and say so in the reason.
- `suppliers` are the suppliers that the item hits directly (for example they are in the affected region).
  `alternatives` are suppliers that the item does not hit but that sell the affected products or could
  offer them. A supplier is never in both lists.
- Compare dates with the plan weeks. An effect that starts after the last plan week is "watch", not
  "affects_plan". If the text gives no date, leave the dates null.
- Quote exactly one sentence of the news item, copied word for word.
"""


def _customers_text(customers: list[dict], data: dict) -> str:
    names = {warehouse_id: warehouse["name"] for warehouse_id, warehouse in data["warehouses"].items()}
    return "Customers (retailers we deliver to, warehouse): " + ", ".join(
        f"{customer['name']} ({names.get(customer['warehouse_id'], '?')})" for customer in customers
    )


def build_input(news: News, data: dict, customers: list[dict], matches: Matches) -> str:
    candidates = matches.model_dump(exclude_defaults=True)
    return "\n".join(
        [
            "<catalog>",
            understand._catalog(data),  # pylint: disable=protected-access - the same catalog as the rule reading
            _customers_text(customers, data),
            "</catalog>",
            "<candidates_found_by_code>",
            json.dumps(candidates, ensure_ascii=False) if candidates else "none",
            "</candidates_found_by_code>",
            "<news>",
            news.full_text(),
            "</news>",
        ]
    )


# Checked result ------------------------------------------------------------------------------


class Assessment(pydantic.BaseModel):
    id: str
    title: str
    source: str
    relevance: Relevance
    model_relevance: Relevance
    reason: str
    products: list[Mention]
    suppliers: list[Mention]
    alternatives: list[Mention]
    lanes: list[str] = pydantic.Field(description="Supplier and product pairs of the affected products.")
    effects: list[str]
    from_date: str | None
    to_date: str | None
    quote: str
    quote_found: bool
    matches: Matches
    notes: list[str] = pydantic.Field(description="What code corrected or could not confirm.")


def _resolve(names: list[str], catalog: dict[int, dict]) -> tuple[list[Mention], list[str]]:
    """Exact names (case ignored) first; otherwise a unique name that starts with the given text."""
    found, unknown = [], []
    for name in names:
        wanted = name.strip().lower()
        exact = [item_id for item_id, item in catalog.items() if item["name"].lower() == wanted]
        prefix = [item_id for item_id, item in catalog.items() if item["name"].lower().startswith(wanted)]
        hits = exact or (prefix if len(prefix) == 1 else [])
        if hits and all(mention.id != hits[0] for mention in found):
            found.append(Mention(id=hits[0], name=catalog[hits[0]]["name"], how="model"))
        elif not hits:
            unknown.append(name)
    return sorted(found, key=lambda mention: mention.id), unknown


def _date(value: str | None) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(value) if value else None
    except ValueError:
        return None


def check(news: News, reading: Reading, matches: Matches, data: dict) -> Assessment:
    """Turn the model's reading into a checked assessment."""
    notes = []
    products, unknown_products = _resolve(reading.products, data["products"])
    suppliers, unknown_suppliers = _resolve(reading.suppliers, data["suppliers"])
    alternatives, unknown_alternatives = _resolve(reading.alternatives, data["suppliers"])
    hit = {mention.id for mention in suppliers}
    alternatives = [mention for mention in alternatives if mention.id not in hit]
    for name in unknown_products + unknown_suppliers + unknown_alternatives:
        notes.append(f"'{name}' is not in our data and was left out.")
    relevance = reading.relevance
    start: datetime.date = data["planning_start"]
    end = start + datetime.timedelta(days=7 * len(data["weeks"]) - 1)
    from_date, to_date = _date(reading.from_date), _date(reading.to_date)
    if (reading.from_date and from_date is None) or (reading.to_date and to_date is None):
        notes.append("A date of the model was not a valid date and was ignored.")
    if relevance == "affects_plan" and not (products or suppliers):
        relevance = "watch"
        notes.append("No product or supplier of ours is affected, so it cannot change the plan.")
    last_order_day = start + datetime.timedelta(days=7 * (len(data["weeks"]) - 1))
    if relevance == "affects_plan" and from_date and from_date > last_order_day:
        relevance = "watch"
        notes.append(
            f"The effect starts on {from_date:%d %b %Y}. The last orders of the plan are placed in the week of "
            f"{last_order_day:%d %b %Y} (a week counts in the month of its Monday), so no order of the plan is hit."
        )
    if relevance == "affects_plan" and to_date and to_date < start:
        relevance = "watch"
        notes.append(f"The effect ends on {to_date:%d %b %Y}, before the plan starts.")
    quote_found = ingest.quote_found(reading.quote, [news.full_text()])
    if not quote_found:
        notes.append("The quoted sentence is not in the news item word for word.")
    product_ids = {mention.id for mention in products}
    lanes = [
        f"{data['suppliers'][supplier_id]['name']} -> {data['products'][product_id]['name']}"
        for supplier_id, product_id in sorted(data["lanes"])
        if product_id in product_ids
    ]
    return Assessment(
        id=news.id,
        title=news.title,
        source=news.source,
        relevance=relevance,
        model_relevance=reading.relevance,
        reason=reading.reason,
        products=products,
        suppliers=suppliers,
        alternatives=alternatives,
        lanes=lanes,
        effects=list(dict.fromkeys(reading.effects)),
        from_date=from_date.isoformat() if from_date else None,
        to_date=to_date.isoformat() if to_date else None,
        quote=reading.quote,
        quote_found=quote_found,
        matches=matches,
        notes=notes,
    )


@dataclasses.dataclass
class Assessor:
    """Assesses news items with one model call each (cached by the client)."""

    client: llm.Llm
    data: dict
    customers: list[dict]

    def assess(self, news: News) -> Assessment:
        matches = match(news.full_text(), self.data, self.customers)
        reading = self.client.structured(
            PROMPT_VERSION, INSTRUCTIONS, build_input(news, self.data, self.customers, matches), Reading
        )
        return check(news, reading, matches, self.data)

    def assess_all(self, items: list[News]) -> list[Assessment]:
        order = {"affects_plan": 0, "watch": 1, "not_relevant": 2}
        return sorted((self.assess(news) for news in items), key=lambda found: (order[found.relevance], found.id))

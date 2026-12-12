"""Find missing and wrong values in the data with general checks, so a rule that needs one can report it.

A gap that no rule needs never stops a plan: the issues only matter when a rule depends on the value
(see legacy/rules/compile.py). Nothing here is specific to one dataset.
"""

import statistics
from dataclasses import dataclass

from rules.scope import COUNTRY_CODES

# A price this many times above or below the other suppliers' prices of the same product is suspicious.
PRICE_OUTLIER_FACTOR = 5


@dataclass(frozen=True)
class Issue:
    entity: str        # "supplier", "lane", "product", "warehouse"
    key: tuple         # (supplier,) / (supplier, product) / (product,) / (warehouse,)
    field: str         # "country", "lead_time", "price", "shelf_life", ...
    text: str          # for the planner: names the entity and the value


def scan(data) -> list[Issue]:
    issues = []
    for supplier_id, supplier in data.suppliers.items():
        country = (supplier.get("country") or "").strip()
        if not country:
            issues.append(Issue("supplier", (supplier_id,), "country", f"{supplier['name']} has no country"))
        elif country.upper() in COUNTRY_CODES:
            issues.append(Issue("supplier", (supplier_id,), "country",
                                f"the country of {supplier['name']} is written as the code '{country}'"))
    for lane in data.skipped_lanes:
        names = f"{data.suppliers[lane['SupplierId']]['name']} / {data.products[lane['ProductId']]['name']}"
        issues.append(Issue("lane", (lane["SupplierId"], lane["ProductId"]), "lead_time",
                            f"the lead time of {names} is missing"))
    # Prices: compare each lane with the median price of its product category (robust when a product has
    # only two suppliers, where each price would look wrong next to the other).
    offers = [(s, p, lane["price"]) for (s, p), lane in data.lanes.items()]
    offers += [(lane["SupplierId"], lane["ProductId"], lane["price"]) for lane in data.skipped_lanes]
    for supplier_id, product_id, price in offers:
        names = f"{data.suppliers[supplier_id]['name']} / {data.products[product_id]['name']}"
        category = data.products[product_id]["category"]
        others = [o for s, p, o in offers if (s, p) != (supplier_id, product_id) and o
                  and data.products[p]["category"] == category]
        if price is None or price <= 0:
            issues.append(Issue("lane", (supplier_id, product_id), "price", f"the price of {names} is {price}"))
        elif others:
            typical = statistics.median(others)
            if price > PRICE_OUTLIER_FACTOR * typical or price * PRICE_OUTLIER_FACTOR < typical:
                issues.append(Issue("lane", (supplier_id, product_id), "price",
                                    f"the price of {names} is {price:,.2f} euros per unit, while {category} "
                                    f"products typically cost about {typical:,.2f} euros"))
    for product_id, product in data.products.items():
        shelf_life = product.get("shelf_life_days")
        if shelf_life is None or shelf_life <= 0:
            issues.append(Issue("product", (product_id,), "shelf_life",
                                f"the shelf life of {product['name']} is {shelf_life} days"))
    for warehouse_id, warehouse in data.warehouses.items():
        if not warehouse.get("capacity") or warehouse["capacity"] <= 0:
            issues.append(Issue("warehouse", (warehouse_id,), "capacity",
                                f"the capacity of {warehouse['name']} is {warehouse.get('capacity')}"))
    return issues

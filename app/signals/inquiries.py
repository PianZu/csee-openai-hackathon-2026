"""Step 2 of bonus track B: draft inquiries to the suppliers who could help.

Code decides whom to ask and what, from the checked assessment and the data. Each supplier gets
one role:

- hit: the news hits the supplier and it sells us an affected product -> how much, at what price?
- current: it sells us an affected product and is not hit -> can it deliver more?
- new_source: it sells nothing affected, but products of the same categories -> can it offer them?
- hit_check: the news hits the supplier, but it sells nothing affected -> are its deliveries affected?

The texts come from templates with facts only (the news quote, products, plan dates, planned
quantities), so a draft cannot promise or invent anything. Drafts are never sent: this module has
no way to send e-mail, and suppliers have no addresses in our data.
"""

import datetime
from typing import Literal

import pydantic

from app.signals.assess import Assessment

Role = Literal["hit", "current", "new_source", "hit_check"]
ROLE_ORDER = {"hit": 0, "current": 1, "new_source": 2, "hit_check": 3}


class Draft(pydantic.BaseModel):
    id: str
    signal: str
    supplier_id: int
    supplier: str
    role: Role
    products: list[str]
    subject: str
    text: str
    status: Literal["draft"] = "draft"


def _names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def plan_period(data: dict) -> tuple[datetime.date, datetime.date]:
    start: datetime.date = data["planning_start"]
    return start, start + datetime.timedelta(days=7 * len(data["weeks"]) - 1)


def roles(assessment: Assessment, data: dict) -> dict[int, tuple[Role, list[int]]]:
    """The role of each supplier to ask, with the products the inquiry is about.

    Nothing for an item that is not relevant. For an item that is only watched (its effect lies outside
    the plan or is vague), only the suppliers of the affected products are asked whether it affects them.
    """
    affected = {mention.id for mention in assessment.products}
    if not affected or assessment.relevance == "not_relevant":
        return {}
    hit = {mention.id for mention in assessment.suppliers}
    categories = {data["products"][product_id]["category"] for product_id in affected}
    sells: dict[int, set[int]] = {}
    for supplier_id, product_id in data["lanes"]:
        sells.setdefault(supplier_id, set()).add(product_id)
    result: dict[int, tuple[Role, list[int]]] = {}
    for supplier_id in sorted(data["suppliers"]):
        own = sells.get(supplier_id, set())
        affected_here = sorted(own & affected)
        if assessment.relevance == "watch":
            if affected_here:
                result[supplier_id] = ("hit_check", affected_here)
        elif supplier_id in hit:
            result[supplier_id] = ("hit", affected_here) if affected_here else ("hit_check", sorted(own))
        elif affected_here:
            result[supplier_id] = ("current", affected_here)
        elif assessment.relevance == "affects_plan" and any(
            data["products"][product_id]["category"] in categories for product_id in own
        ):
            result[supplier_id] = ("new_source", sorted(affected))
    return result


def _planned(orders: list[dict], supplier_id: int, product_ids: list[int]) -> int:
    return sum(
        line["Quantity"] for line in orders if line["SupplierId"] == supplier_id and line["ProductId"] in product_ids
    )


def _text(
    role: Role,
    supplier: str,
    products: list[str],
    assessment: Assessment,
    planned: int | None,
    start: datetime.date,
    end: datetime.date,
) -> str:
    """The text of one draft. ``planned`` is None when the plan's quantities are not known."""
    until = f"{end:%d %B %Y}"
    lines = [f"Dear {supplier} team,", ""]
    source = f" ({assessment.source})" if assessment.source else ""
    lines.append(f"we read the news \"{assessment.title}\"{source}. It says: \"{assessment.quote}\"")
    lines.append("")
    if role == "hit":
        lines.append(f"This may affect your deliveries of {_names(products)} to us.")
        if planned:
            lines.append(f"Between {start:%d %B} and {until} we plan to order about {planned:,} units of these products from you.")
        lines.append("Please let us know:")
        lines.append(f"- how many units you can deliver to us until {until},")
        lines.append("- whether prices change, and for orders from which date,")
        lines.append("- whether lead times or minimum order quantities change.")
    elif role == "current":
        if planned:
            lines.append(f"You supply {_names(products)} to us. Other sources may deliver less in the coming weeks.")
        else:
            lines.append(f"You are listed as a supplier of {_names(products)} for us. Other sources may deliver less in the coming weeks.")
        if planned:
            lines.append(f"Between {start:%d %B} and {until} we plan to order about {planned:,} units of these products from you.")
            lines.append(f"Could you deliver more until {until}? Please let us know:")
        else:
            if planned == 0:
                lines.append("Our current plan does not order these products from you.")
            lines.append(f"How many units could you deliver to us until {until}? Please let us know:")
        lines.append("- the largest quantity you can accept (per week, per month or in total),")
        lines.append("- whether price, minimum order quantity or lead time change.")
    elif role == "new_source":
        lines.append(f"We are looking for additional sources for {_names(products)}.")
        lines.append("Could you offer any of these products? If yes, please let us know:")
        lines.append("- the price per unit,")
        lines.append("- the minimum order quantity and the lead time,")
        lines.append("- the first week in which we can order.")
    else:
        lines.append(f"Does this affect your deliveries of {_names(products)} to us until {until}?")
        lines.append("Please let us know if quantities, prices or lead times change.")
    lines += ["", f"Please also tell us about any closures of your company until {until}.", "", "Best regards", "Purchase planning"]
    return "\n".join(lines)


def drafts(assessment: Assessment, data: dict, orders: list[dict] | None = None) -> list[Draft]:
    """One draft per supplier to ask. ``orders`` (the live plan) adds the planned quantities."""
    start, end = plan_period(data)
    result = []
    for supplier_id, (role, product_ids) in roles(assessment, data).items():
        supplier = data["suppliers"][supplier_id]["name"]
        products = [data["products"][product_id]["name"] for product_id in product_ids]
        planned = _planned(orders, supplier_id, product_ids) if orders is not None else None
        names, until = _names(products), f"until {end:%d %B %Y}"
        subject = {
            "hit": f"Your deliveries of {names} {until}",
            "current": f"More {names} {until}" if planned else f"Quantities of {names} {until}",
            "new_source": f"Request for an offer: {names} ({start:%B} to {end:%B %Y})",
            "hit_check": f"Your deliveries of {names} {until}",
        }[role]
        result.append(
            Draft(
                id=f"{assessment.id}--{supplier_id}",
                signal=assessment.id,
                supplier_id=supplier_id,
                supplier=supplier,
                role=role,
                products=products,
                subject=subject,
                text=_text(role, supplier, products, assessment, planned, start, end),
            )
        )
    return sorted(result, key=lambda draft: (ROLE_ORDER[draft.role], draft.supplier_id))

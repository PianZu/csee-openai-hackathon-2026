"""The language step: turn the planner's message into rule entries (or a question / decline).

The model makes judgements only: which kind fits, which statement is binding, the action
(add / replace / remove), and whether the wording is too vague. Code checks every fact
afterwards (names, data gaps, conflicts, feasibility).
"""

import datetime
import json
from typing import Literal

import pydantic

from app import ingest, llm
from app.rules import kinds, schema

PROMPT_VERSION = "understand-v6"


class ProposedRule(pydantic.BaseModel):
    """One rule entry that the model proposes."""

    model_config = pydantic.ConfigDict(extra="forbid")
    description: str = pydantic.Field(description="One plain sentence that states the rule entry for the planner.")
    quote: str = pydantic.Field(description="The exact words of the message or file that state this rule.")
    rule: schema.Rule


class Understanding(pydantic.BaseModel):
    """The model's reading of one planner message."""

    model_config = pydantic.ConfigDict(extra="forbid")
    outcome: Literal["rules", "question", "decline", "nothing"] = pydantic.Field(
        description=(
            "rules: the message gives (or completes) rules or removes rules. question: the wording is too vague "
            "to plan with. decline: no rule kind can express it. nothing: the message has no planning rule."
        )
    )
    reason: str = pydantic.Field(
        description=(
            "For question/decline/nothing: a short text for the planner that names the cause (product, supplier, "
            "value or rule). For rules: empty."
        )
    )
    names: list[str] = pydantic.Field(description="Products, suppliers, rules or values the question is about.")
    add: list[ProposedRule]
    remove_rule_ids: list[str] = pydantic.Field(
        description="IDs of active rules to remove, only when the planner explicitly replaces or removes them."
    )


INSTRUCTIONS = """You are Agnes, the part of an AI supply chain manager that learns purchase-planning rules.
A planner writes a rule in plain language, or attaches a document that contains it. You translate it into
rule entries in a fixed JSON format. Code that already exists applies the entries; you never write code.

# Output
- outcome "rules": fill `add` with one entry per value and scope (two values = two entries), and/or
  `remove_rule_ids`.
- outcome "question": only when the planner's words leave out a value that the rule needs (for example
  "keep enough stock" with no number) or have two readings that lead to different plans and nothing in
  the message decides between them. Do NOT ask about missing or wrong data, conflicts with active rules or
  feasibility: code checks these. Do NOT ask when a rule is clear; a needless question costs as much as a
  wrong plan.
- outcome "decline": only when no rule kind below can express the rule.
- outcome "nothing": the message and files contain no planning rule.

# Reading documents
Files are split into numbered segments. Find the statements that are binding decisions for purchase
planning and ignore small talk, history, proposals that were not decided, and other topics. In a list or
table, use only rows that the planner asked for (for example only rows with status approved). `quote` must
be copied word for word from the message or the file.

# Rule kinds
{kinds}

# Rule fields
- products: `all` for every product; otherwise names (exact product names from the catalog), categories,
  name_contains (a word in the product name, for groups that the data does not name, like "vanilla"),
  supplied_by (supplier names), supplied_from_countries (+ country_match "any" / "all" only if the planner
  said which; else null. Do not ask about this yourself: code checks which products have suppliers in
  several countries and asks the planner together with any data gaps). exclude_* fields remove products ("drinks do not count" -> exclude_categories).
  Leave products empty for rules about suppliers only.
- suppliers: names; countries; exclude_names ("buy X only from A" -> order_limit for X with exclude_names A).
  Empty = all suppliers.
- warehouses: warehouse names; empty = all.
- weeks: plan weeks (week 1 = first plan week, see calendar). Use `weeks` for a list, from_week/to_week for a
  range (from_week alone = to the end), from_date/to_date (ISO) when the planner gives dates,
  every_n_weeks for a rhythm. mode "except" = the rule applies in all OTHER weeks: "order from A only every
  second week starting in week 1" -> order_limit, max_units 0, every_n_weeks 2, from_week 1, mode except.
  "Order only in weeks 1, 3, 5" -> weeks [1,3,5], mode except. A week restriction that names one supplier
  limits only that supplier's orders; other suppliers stay free unless the planner says that no other
  supplier may be used. This reading is clear; do not ask about it. Leave weeks empty for "always", "this
  quarter" or the whole plan.
- params: the values; leave unused fields null. Days of stock are days of forecast demand; convert weeks to
  days (4 weeks = 28 days). "Safety stock" / "at least N days" -> min_stock with days, at "end".
  "Never more than N days/units of stock" -> max_stock_on_arrival. Percentages: percent_of 40 for "only 40 %
  available", percent_change -25 for "25 % less". A limit on units, spend or orders -> sum_limit; when the
  limit holds per week, per month, per supplier, per product or per warehouse, list these in `each`
  ("at most 3 orders per week" -> each ["week"]; "5,000 units per month" -> each ["month"]). A week belongs
  to the month of its Monday (see calendar); never decline a rule because a week spans two months.
- Add only what the planner states. "Buy the rest elsewhere" or "even at a higher price" only allows other
  suppliers; the planner already gets the cheapest plan, so this needs no entry of its own. Use
  lost_sales_max only when the planner explicitly limits lost sales or says a product must never run out.
- unless: an exception for low stock ("except for products with less than 10 days of stock" ->
  stock_days_below 10).

# Active rules and changes
Active rules stay active. A new rule that adds to an earlier one does not remove it. Put an ID into
`remove_rule_ids` only when the planner says so (replace, remove, delete, no longer, instead of, change of
plan). When the planner replaces only part of a rule, remove it and add entries for what stays.
When the planner corrects data ("supplier X is in Chile", "product Y keeps for 200 days", "the lead time of
X is 3 weeks"), add a data_fact or *_change entry for it, together with the rule entries.

# Answers to your question
When the conversation shows an open question, the new message answers it. Combine the original rule with
the answer into complete entries. If the planner says to apply the rule as written, use the most literal
reading of the original words and do not ask again.
"""


def _kinds_text() -> str:
    return "\n".join(f"- {kind.name}: {kind.summary} Params: {kind.params}." for kind in kinds.KINDS.values())


def _catalog(data: dict) -> str:
    """The data the model needs to name things correctly."""
    lines = ["Products (name | category | suppliers):"]
    for product_id, product in sorted(data["products"].items()):
        suppliers = [data["suppliers"][sid]["name"] for sid, pid in sorted(data["lanes"]) if pid == product_id]
        lines.append(f"- {product['name']} | {product['category']} | {', '.join(suppliers)}")
    lines.append("Suppliers (name | country in the data):")
    for supplier in data["suppliers"].values():
        lines.append(f"- {supplier['name']} | {supplier['country'] or 'missing'}")
    lines.append("Warehouses: " + ", ".join(warehouse["name"] for warehouse in data["warehouses"].values()))
    lines.append("Categories: " + ", ".join(sorted({product["category"] for product in data["products"].values()})))
    start: datetime.date = data["planning_start"]
    calendar = []
    for week in data["weeks"]:
        monday = start + datetime.timedelta(days=7 * (week - 1))
        calendar.append(
            f"week {week}: {monday} to {monday + datetime.timedelta(days=6)} (month: {monday:%B %Y})"
        )
    lines.append("Plan calendar (orders are placed in these weeks):\n" + "\n".join(calendar))
    return "\n".join(lines)


def build_input(
    data: dict,
    active_rules: list[dict],
    history: list[dict],
    text: str,
    documents: list[ingest.Document],
    review: str = "",
) -> str:
    """Assemble the user input for the model."""
    parts = ["<catalog>", _catalog(data), "</catalog>", "<active_rules>"]
    parts += [json.dumps(rule, ensure_ascii=False) for rule in active_rules] or ["none"]
    parts.append("</active_rules>")
    if history:
        parts.append("<conversation>")
        parts += [f"{turn['role']}: {turn['text']}" for turn in history]
        parts.append("</conversation>")
    parts += ["<message>", text, "</message>"]
    parts += [document.render() for document in documents]
    if review:
        parts.append(review)
    return "\n".join(parts)


def understand(
    client: llm.Llm,
    data: dict,
    active_rules: list[dict],
    history: list[dict],
    text: str,
    documents: list[ingest.Document],
    review: str = "",
) -> Understanding:
    """Ask the model for its reading of the message; ``review`` is feedback on a previous reading."""
    instructions = INSTRUCTIONS.replace("{kinds}", _kinds_text())
    user_input = build_input(data, active_rules, history, text, documents, review)
    return client.structured(PROMPT_VERSION, instructions, user_input, Understanding)

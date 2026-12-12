"""Step 3 of bonus track B: find the constraints in a supplier's reply, one candidate each.

One structured model call splits a reply into statements: a binding constraint (with its rule
entries), an unclear one (with the question for the planner), a confirmation that nothing changes,
or text that does not concern purchasing. Code then checks each candidate:

- the quote must be in the reply word for word,
- a supplier can only state facts about itself: a rule must name the replying supplier (code adds
  the name when the model left it out), and kinds such as demand or safety stock are not a
  supplier's to set,
- an unclear statement is never turned into a rule.

A candidate is never active by itself. The agent runs one candidate at a time through the normal
pipeline (resolve, data checks, conflicts, solve, self-check), and only POST /approve activates it.
"""

from typing import Literal

import pydantic

from app import ingest, llm, understand
from app.rules import schema
from app.signals.sources import Reply

PROMPT_VERSION = "signal-reply-v1"
Statement = Literal["constraint", "unclear", "no_change", "not_relevant"]
SUPPLIER_KINDS = {
    "order_limit",
    "sum_limit",
    "order_size_min",
    "line_multiple",
    "lane_add",
    "price_change",
    "lead_time_change",
    "moq_change",
    "extra_cost",
}


class Item(pydantic.BaseModel):
    """One statement of the reply."""

    model_config = pydantic.ConfigDict(extra="forbid")
    statement: Statement = pydantic.Field(
        description=(
            "constraint: a binding limit, price, new product, pack size or closure that the plan must respect. "
            "unclear: a constraint whose dates or values are too vague to apply. no_change: the supplier confirms "
            "that something stays as it is. not_relevant: small talk, other products' availability as usual, "
            "plans for after the plan weeks, things the supplier does not offer."
        )
    )
    description: str = pydantic.Field(description="One plain sentence for the planner.")
    quote: str = pydantic.Field(description="The exact words of the reply that state it.")
    rules: list[schema.Rule] = pydantic.Field(
        description=(
            "For a constraint: the rule entries that express it together (for example a new product and the first "
            "week in which it can be ordered). Empty for all other statements."
        )
    )
    question: str = pydantic.Field(description="For an unclear statement: the question to the planner; otherwise empty.")


class ReplyReading(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    summary: str = pydantic.Field(description="One sentence: what the reply means for the purchase plan.")
    items: list[Item]


def _rule_guide() -> str:
    """The rule kinds and fields, shared with the reading of planner messages."""
    text = understand.INSTRUCTIONS.replace("{kinds}", understand._kinds_text())  # pylint: disable=protected-access
    start, end = text.index("# Rule kinds"), text.index("# Active rules and changes")
    return text[start:end].strip()


INSTRUCTIONS = """You are Agnes, an AI supply chain manager. The company asked a supplier about its deliveries,
and the supplier replied. Split the reply into statements and translate each binding constraint into rule
entries in a fixed JSON format. Code that already exists applies the entries; you never write code.

# Statements
- One item per constraint: a quantity limit, a new price, a new product offer, a pack size, a closure.
  A new product with a first possible order week is one item with two entries (lane_add, and order_limit
  with max_units 0 for the weeks before). A price that changes for orders from a date is price_change with
  weeks from_date.
- A closure in which the supplier accepts no orders is order_limit with max_units 0 in those weeks. Use the
  dates as written (from_date/to_date). A closure whose dates are vague ("in spring", "the first half of
  February") is "unclear": ask the planner for the exact dates, and add no rule.
- "Stays unchanged", "no limit", "as usual" are "no_change". Products the supplier does not make, small talk
  and plans after the plan weeks are "not_relevant". Do not invent rules for them.
- Every rule entry names the replying supplier in suppliers.names, and the products it concerns.
- quote: copied word for word from the reply.

{guide}
"""


def build_input(reply: Reply, supplier: str, data: dict) -> str:
    return "\n".join(
        [
            "<catalog>",
            understand._catalog(data),  # pylint: disable=protected-access - the same catalog as the rule reading
            "</catalog>",
            f'<reply supplier="{supplier}">',
            f"Subject: {reply.subject}",
            "",
            reply.text,
            "</reply>",
        ]
    )


class Candidate(pydantic.BaseModel):
    """A checked statement of a reply. Only a 'constraint' with rules can be proposed."""

    id: str
    reply: str
    supplier: str
    statement: Statement
    description: str
    quote: str
    quote_found: bool
    rules: list[schema.Rule]
    question: str
    notes: list[str]

    @property
    def proposable(self) -> bool:
        return self.statement == "constraint" and bool(self.rules)


class ReplyResult(pydantic.BaseModel):
    reply: str
    supplier_id: int | None
    supplier: str
    subject: str
    summary: str
    candidates: list[Candidate]


def _own_rule(rule: schema.Rule, supplier: str) -> tuple[schema.Rule | None, str]:
    """The rule restricted to the replying supplier, or None with the reason why it is not the supplier's."""
    if rule.kind not in SUPPLIER_KINDS:
        return None, f"A {rule.kind} rule is not a supplier's to set."
    names = rule.suppliers.names
    if rule.suppliers.countries or rule.suppliers.exclude_names:
        return None, "The rule names suppliers by country or by exclusion; a reply can only speak for its supplier."
    if not names:
        selector = rule.suppliers.model_copy(update={"names": [supplier]})
        return rule.model_copy(update={"suppliers": selector}), ""
    if [name.strip().lower() for name in names] != [supplier.lower()]:
        return None, f"The rule names {', '.join(names)}, but the reply comes from {supplier}."
    return rule, ""


def check(reply: Reply, supplier: str, reading: ReplyReading) -> ReplyResult:
    """Turn the model's reading into checked candidates."""
    candidates = []
    for index, item in enumerate(reading.items, start=1):
        notes, rules = [], []
        statement = item.statement
        quote_found = bool(item.quote.strip()) and _quote_found(item.quote, reply.text)
        if statement == "constraint":
            for rule in item.rules:
                own, reason = _own_rule(rule, supplier)
                if own is None:
                    notes.append(reason)
                else:
                    rules.append(own)
            if not rules:
                statement = "unclear"
                notes.append("No rule entry is left that this supplier can state.")
            elif not quote_found:
                statement = "unclear"
                notes.append("The quoted words are not in the reply, so the constraint is not proposed.")
        elif item.rules:
            notes.append(f"The model gave rule entries for a '{statement}' statement; they were left out.")
        question = item.question
        if statement == "unclear" and not question:
            question = f"Please confirm the exact values for: {item.description}"
        candidates.append(
            Candidate(
                id=f"{reply.id}--{index}",
                reply=reply.id,
                supplier=supplier,
                statement=statement,
                description=item.description,
                quote=item.quote,
                quote_found=quote_found,
                rules=rules if statement == "constraint" else [],
                question=question if statement == "unclear" else "",
                notes=notes,
            )
        )
    return ReplyResult(
        reply=reply.id,
        supplier_id=reply.supplier_id,
        supplier=supplier,
        subject=reply.subject,
        summary=reading.summary,
        candidates=candidates,
    )


def _quote_found(quote: str, text: str) -> bool:
    """The quote is in the text (whitespace, case and the quote marks around it ignored)."""
    return ingest.quote_found(quote.strip().strip("\"'“”"), [text])


def read(client: llm.Llm, reply: Reply, data: dict) -> ReplyResult:
    """Read one reply into candidates (one model call, cached by the client)."""
    if reply.supplier_id is None:
        return ReplyResult(
            reply=reply.id,
            supplier_id=None,
            supplier="",
            subject=reply.subject,
            summary="I cannot tell which supplier sent this reply, so I do not read rules from it.",
            candidates=[],
        )
    supplier = data["suppliers"][reply.supplier_id]["name"]
    instructions = INSTRUCTIONS.replace("{guide}", _rule_guide())
    reading = client.structured(PROMPT_VERSION, instructions, build_input(reply, supplier, data), ReplyReading)
    return check(reply, supplier, reading)

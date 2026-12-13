"""The verify step: a second model call checks the proposed entries against the planner's words.

Code renders each entry from what it resolves to (product names, blocked weeks, values), so the check
covers the whole path from words to plan, not only the JSON. The model only compares; it never edits
entries. A mismatch first triggers one new reading with the findings as feedback (see ``app.agent``);
only a mismatch that remains becomes a question.
"""

import json
from typing import Literal

import pydantic

from app import ingest, llm, understand
from app.rules import engine, kinds, resolve, schema

PROMPT_VERSION = "verify-v1"
# Issues about the data, not about the reading; the agent reports them as data gaps.
DATA_ISSUE_CODES = frozenset({"missing_value", "bad_value"})

Field = Literal["action", "kind", "products", "suppliers", "warehouses", "weeks", "values", "exception"]


class Problem(pydantic.BaseModel):
    """One difference between the planner's words and an entry."""

    model_config = pydantic.ConfigDict(extra="forbid")
    field: Field
    planner_says: str = pydantic.Field(description="What the planner's words say, quoted or close to the words.")
    entry_says: str = pydantic.Field(description="What the entry does instead.")


class EntryCheck(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")
    entry: int = pydantic.Field(description="The entry number as shown.")
    problems: list[Problem] = pydantic.Field(description="Empty when the entry matches the planner's words.")


class Verification(pydantic.BaseModel):
    """The verdict on all entries of one reading."""

    model_config = pydantic.ConfigDict(extra="forbid")
    entries: list[EntryCheck]
    missing: list[str] = pydantic.Field(
        description="Binding statements of the planner that no entry covers (quote them). Empty when none."
    )

    @property
    def ok(self) -> bool:
        return not self.missing and not any(check.problems for check in self.entries)

    def findings(self) -> list[str]:
        lines = [
            f"Entry {check.entry}, {problem.field}: the planner says {problem.planner_says!r}, "
            f"the entry does {problem.entry_says!r}."
            for check in self.entries
            for problem in check.problems
        ]
        lines += [f"Not covered by any entry: {statement!r}." for statement in self.missing]
        return lines


INSTRUCTIONS = """You check the work of a colleague. A planner wrote a purchase-planning rule (in a message, a
conversation or a file). The colleague turned it into entries. Code shows below what each entry does to the
plan: the products, suppliers, warehouses and weeks it resolves to, and its values.

Compare each entry with the planner's words and report only differences that would change the purchase plan:
- action: an entry adds, replaces or removes something the planner did not ask for, or misses a removal or
  replacement the planner asked for.
- kind: the entry limits or requires something else than the planner said (for example a minimum instead
  of a maximum, a per-line limit instead of a total).
- products / suppliers / warehouses: the resolved list includes something the planner excluded, or leaves
  out something the planner included. Use the catalog to check groups such as categories or name words.
- weeks: the resolved weeks differ from the planner's weeks, dates, months or rhythm.
- values: a number, unit, percentage or per-period grouping differs.
- exception: an exception is missing, added or different.
List in `missing` each binding statement of the planner that no entry covers.

These conventions are correct and are not differences:
- Days of stock are days of forecast demand; 1 week = 7 days. Safety stock is a minimum at the end of each
  week. "Never more than N days/units" is checked in the weeks in which an order arrives.
- No week restriction, "always" and "this quarter" mean all plan weeks. A week belongs to the month of its
  Monday (see the calendar). "Only in weeks X" or "only every n-th week" blocks orders in all other weeks.
- An empty warehouse or supplier list means all. A limit "per week/month/supplier/product/warehouse" holds
  separately for each group.
- "Buy the rest elsewhere" or "even at a higher price" needs no entry: the plan already uses the other
  suppliers at the lowest cost. A data correction stated by the planner is an entry of its own.
- In a conversation, a later answer completes or changes the earlier rule; judge the combination. When the
  planner says to apply the rule as written, the most literal reading is correct.
- Ignore wording, descriptions, rounding to whole units, and statements in files that are not binding
  decisions (proposals that were rejected, open topics, history, small talk, rows the planner did not ask for).
Report nothing when an entry is a reasonable reading of the planner's words. Do not report doubts.
"""


def _names(ids: list | None, table: dict, field: str = "name", limit: int = 40) -> str:
    if ids is None:
        return "all"
    names = [table[item][field] for item in ids if item in table]
    shown = ", ".join(names[:limit])
    return f"{shown} ... ({len(names)} in total)" if len(names) > limit else (shown or "none")


def _weeks_text(rule: schema.Rule, weeks: list[int] | None, all_weeks: list[int]) -> str:
    if weeks is None or list(weeks) == list(all_weeks):
        return "all plan weeks"
    listed = ", ".join(map(str, weeks)) or "none"
    if rule.kind == "order_limit" and rule.params.max_units == 0:
        return f"orders blocked in weeks {listed}; orders allowed in all other weeks"
    return f"weeks {listed}"


def _unresolved_text(error: engine.CompileError) -> str:
    if isinstance(error.reason, resolve.ResolveError) and all(
        issue.code in DATA_ISSUE_CODES for issue in error.reason.issues
    ):
        return ("(code cannot resolve the selection yet because of a data problem, which it reports to "
                "the planner separately; judge the selection as written)")
    return f"(code could not resolve it: {error.reason})"


def _scope_in_context(data: dict, rule: schema.Rule, context: list[schema.Rule], findings: list | None) -> dict | None:
    """The entry's scope when compiled after the data-changing rules it may depend on; None if that fails too."""
    rules = [(f"context{index}", other) for index, other in enumerate(context)] + [("entry", rule)]
    try:
        return engine.compile_rules(data, rules, findings).compiled["entry"].scope
    except engine.CompileError:
        return None


def render_entry(
    data: dict, rule: schema.Rule, findings: list | None = None, context: list[schema.Rule] | None = None
) -> str:
    """Describe what one entry does, from the values code resolves it to.

    The entry is compiled alone first. Only when that fails, it is compiled after ``context``: the
    data-changing rules (active ones and other entries of the same reading) it may depend on, such as a
    new supply lane or a corrected country.
    """
    params = {key: value for key, value in rule.params.model_dump().items() if value not in (None, [])}
    unless = {key: value for key, value in rule.unless.model_dump().items() if value is not None}
    summary, _ = understand.KIND_GUIDE[rule.kind]
    lines = [f"kind {rule.kind}: {summary}"]
    try:
        program = engine.compile_rules(data, [("entry", rule)], findings)
        scope = program.compiled["entry"].scope
    except engine.CompileError as error:
        scope = _scope_in_context(data, rule, context, findings) if context else None
        if scope is None:
            lines.append(_unresolved_text(error))
    if scope is not None:
        if "lanes" in scope:
            lanes = [f"{data['suppliers'][s]['name']} -> {data['products'][p]['name']}" for s, p in scope["lanes"]
                     if s in data["suppliers"] and p in data["products"]]
            lines.append("supply lanes: " + (", ".join(lanes) or "none (new lane)"))
        if "country" in scope:
            lines.append(f"data correction: country of {_names(scope.get('suppliers'), data['suppliers'])} "
                         f"= {scope['country']}")
        if "shelf_life_days" in scope:
            lines.append(f"data correction: shelf life of {_names(scope.get('products'), data['products'])} "
                         f"= {scope['shelf_life_days']} days")
        if "products" in scope:
            lines.append("products: " + _names(scope["products"], data["products"]))
        if "suppliers" in scope and "country" not in scope:
            lines.append("suppliers: " + _names(scope["suppliers"], data["suppliers"]))
        if "warehouses" in scope:
            lines.append("warehouses: " + _names(scope["warehouses"], data["warehouses"]))
        if "weeks" in scope:
            lines.append(_weeks_text(rule, scope["weeks"], data["weeks"]))
    else:
        lines.append("selection as written: " + rule.model_dump_json(exclude_defaults=True, exclude={"description"}))
    lines.append("values: " + (json.dumps(params) if params else "none"))
    if unless:
        lines.append("exception: the limit does not apply to a line whose product's start stock is below "
                     + json.dumps(unless))
    return "\n  ".join(lines)


def build_input(
    data: dict,
    active_rules: list[dict],
    history: list[dict],
    text: str,
    documents: list[ingest.Document],
    reading: understand.Understanding,
    findings: list | None = None,
    active_stored: list[schema.StoredRule] | None = None,
) -> str:
    """The model input; ``active_stored`` gives the active rules that an entry may depend on."""
    data_rules = [
        stored.rule for stored in active_stored or []
        if stored.id not in reading.remove_rule_ids and kinds.get(stored.rule.kind).changes_data
    ]
    parts = ["<catalog>", understand._catalog(data), "</catalog>", "<active_rules>"]  # pylint: disable=protected-access
    parts += [json.dumps(rule, ensure_ascii=False) for rule in active_rules] or ["none"]
    parts.append("</active_rules>")
    if history:
        parts += ["<conversation>"] + [f"{turn['role']}: {turn['text']}" for turn in history] + ["</conversation>"]
    parts += ["<message>", text, "</message>"]
    parts += [document.render() for document in documents]
    parts.append("<entries>")
    number = 0
    for proposed in reading.add:
        number += 1
        siblings = [
            other.rule for other in reading.add
            if other is not proposed and kinds.get(other.rule.kind).changes_data
        ]
        parts.append(f"Entry {number} (add; quote: {proposed.quote!r}):\n  "
                     + render_entry(data, proposed.rule, findings, data_rules + siblings))
    active = {rule["id"]: rule for rule in active_rules}
    for rule_id in reading.remove_rule_ids:
        number += 1
        target = active.get(rule_id, {})
        parts.append(f"Entry {number} (remove active rule {rule_id}; its quote: {target.get('quote', 'unknown')!r})")
    parts.append("</entries>")
    return "\n".join(parts)


def verify(
    client: llm.Llm,
    data: dict,
    active_rules: list[dict],
    history: list[dict],
    text: str,
    documents: list[ingest.Document],
    reading: understand.Understanding,
    findings: list | None = None,
    active_stored: list[schema.StoredRule] | None = None,
) -> Verification:
    """Ask the model whether the entries match the planner's words."""
    user_input = build_input(data, active_rules, history, text, documents, reading, findings, active_stored)
    return client.structured(PROMPT_VERSION, INSTRUCTIONS, user_input, Verification)


def feedback(findings: list[str], missing_quotes: list[str]) -> str:
    """The text that a second reading gets about the first one."""
    lines = ["<review>",
             "A reviewer compared your previous entries with the planner's words and reported the points below.",
             "Correct the entries where the reviewer is right. Keep an entry where the planner's words support it.",
             "Return the complete reading again."]
    lines += [f"- {line}" for line in findings]
    lines += [f"- The quote {quote!r} is not copied word for word from the message or file." for quote in missing_quotes]
    lines.append("</review>")
    return "\n".join(lines)

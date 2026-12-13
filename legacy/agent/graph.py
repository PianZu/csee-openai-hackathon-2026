"""The LangGraph agent that turns a planner's message (and its attachments) into a reply and rule changes.

    load_context -> agent <-> tools
                      |
                      v (SubmitAnswer)
                   resolve -> respond

`agent` is the only node that calls the model. It may read attachments and turn dates into weeks as often as
it needs, and it ends by calling SubmitAnswer: the reply type and the changes (add / replace / remove), each
rule built from the general parts in legacy/rules/registry.py. `resolve` is plain code: it resolves scopes to ids,
checks each rule and the data it needs, and turns anything it cannot settle into a question or data gap.
Conflicts and impossible rules are checked later with numbers (legacy/rules/feasibility.py and the solver).
"""

import json
import os
import sqlite3
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, Field

from agent import tracing
from agent.tools import read_attachment, week_calendar, weeks_for_dates
from rules import registry
from rules.compile import compile_rule
from rules.data_quality import scan
from rules.scope import NeedsAnswer

MODEL = os.environ.get("OPENAI_MODEL", "gpt-6-luna")
MAX_AGENT_STEPS = 8  # model turns before the agent must submit
TOOLS = [read_attachment, weeks_for_dates]


# --- what the model submits: rules built from general parts ----------------------------------------


class ProductSelector(BaseModel):
    """Which products. ids, categories and name_contains ADD products (none of them = all products);
    supplier_ids / supplier_countries then KEEP products by their suppliers; exclude_* REMOVE products."""

    ids: list[int] | None
    categories: list[str] | None
    name_contains: list[str] | None = Field(description="Words in product names, e.g. ['coconut'].")
    supplier_ids: list[int] | None = Field(description="Keep products that these suppliers deliver.")
    supplier_countries: list[str] | None = Field(description="Keep products by the country of their suppliers.")
    country_match: Literal["any", "all", "none"] | None = Field(
        description="any: at least one supplier there; all: every supplier there; none: no supplier there "
                    "(for 'all other products'). null when the planner did not say it.")
    exclude_ids: list[int] | None
    exclude_categories: list[str] | None


class SupplierSelector(BaseModel):
    ids: list[int] | None
    countries: list[str] | None


class WeekSelector(BaseModel):
    """Which weeks (1-13). weeks, or from_week..to_week; then every/start_week keeps every n-th week;
    except_weeks removes weeks; complement=true means the rule applies in all OTHER weeks."""

    weeks: list[int] | None
    from_week: int | None
    to_week: int | None
    every: int | None
    start_week: int | None
    except_weeks: list[int] | None
    complement: bool | None


class RuleParams(BaseModel):
    """Fill only the fields of the rule's type; all others null."""

    position: Literal["end", "start", "start_on_arrival"] | None
    bound: Literal["min", "max"] | None
    unit: Literal["units", "days"] | None
    value: float | None
    max_units: int | None
    multiple: int | None
    min_units: int | None
    unless_below_unit: Literal["units", "days"] | None
    unless_below_value: float | None
    measure: Literal["quantity", "spend", "orders"] | None
    op: Literal["<=", ">="] | None
    penalty_per_unit: float | None
    max_value: float | None
    max_share_percent: float | None
    field: Literal["capacity", "price", "lead_time", "min_order_quantity", "demand", "supplier_country", "new_lane"] | None
    mode: Literal["set", "percent_of", "change_percent", "add"] | None
    text: str | None
    price: float | None
    lead_time_weeks: int | None
    min_order_quantity: int | None


class RuleSpec(BaseModel):
    type: Literal["stock_bound", "line_limit", "total_limit", "order_minimum", "stock_value_limit",
                  "lost_sales_limit", "data_change"]
    description: str = Field(description="The rule in one plain sentence, as the planner would say it.")
    source: str = Field(description="'message', or the file and its section, row or line.")
    products: ProductSelector | None
    suppliers: SupplierSelector | None
    warehouses: list[int] | None
    weeks: WeekSelector | None
    params: RuleParams


class Change(BaseModel):
    op: Literal["add", "replace", "remove"]
    target_rule_ids: list[str] | None = Field(description="Active rule ids that replace/remove acts on.")
    rules: list[RuleSpec] | None = Field(description="New rules for add and replace; null for remove.")


class SubmitAnswer(BaseModel):
    """Submit the final answer to the planner. Call it exactly once, after reading what you need."""

    type: Literal["proposal", "question", "data_gap", "decline"]
    text: str = Field(description="Reply to the planner. For a proposal, restate what changes. For a question, "
                                  "data_gap or decline, name the cause: the product, supplier, rule or value.")
    changes: list[Change] = Field(description="For a proposal: the rule changes. Empty for other types.")


SYSTEM_PROMPT = """You are Agnes, an AI supply chain manager. A planner teaches you business rules for a
13-week purchase plan (weeks 1-13 of 2027). You express each rule as data built from general parts.
You never write code.

RULE TYPES (params; null scope = all):
- stock_bound: stock of each product in each warehouse. position end (end of week) | start (start of week,
  after deliveries) | start_on_arrival (only in weeks in which a new order arrives); bound min|max;
  unit units|days (days of average demand; "four weeks" = 28 days); value.
  Safety stock / minimum stock = min at end. "Never more than X days in a week in which an order arrives"
  = max on start_on_arrival. "Never hold more than X" without arrival wording = max at start_on_arrival too.
- line_limit: each order line (supplier, product, warehouse, order week). max_units (0 = no orders, e.g. a
  closure), multiple (pallet/pack size), min_units; optional exception unless_below_unit/value: the limit is
  lifted when the product's stock at the start of the order week is below it. "Order from X only in weeks A"
  = max_units 0 with weeks {weeks: A, complement: true}. "Only every second week starting in week 1" = weeks
  {every: 2, start_week: 1, complement: true}. A closure ("Do not order from X in weeks A", "X is closed in
  weeks A") = max_units 0 with weeks {weeks: A}, complement null: complement is only for "only in" wording.
- total_limit: total over all order lines in scope. measure quantity|spend|orders, op <=|>=, value.
  "A supplier can deliver at most N units" = quantity <= N with suppliers. Spend = quantity x price, excludes
  order costs. A rule that only ADDS A COST (surcharge, fee) = value 0, op <=, penalty_per_unit = the cost per
  unit/euro/order. A soft limit ("each unit above costs X") = penalty_per_unit X.
- order_minimum: min_units per order (one supplier, one warehouse, one week) over the products in scope.
- stock_value_limit: max_value euros of stock per warehouse at the end of each week.
- lost_sales_limit: max_units or max_share_percent of lost sales over the scope.
- data_change: a value in the data changes. field capacity|price|lead_time|min_order_quantity|demand|
  supplier_country|new_lane; mode set|percent_of|change_percent|add with value ("only 40% of capacity" =
  percent_of 40; "prices rise 10%" = change_percent 10); text for supplier_country; price, lead_time_weeks,
  min_order_quantity for new_lane (a supplier starts to offer a product). Use warehouses/weeks/suppliers/products
  for where it applies. When the planner corrects or supplies a value (e.g. "X is in Vietnam"), add a data_change.

SCOPES: Use ids from the catalog. Use categories / name_contains / exclude_* for groups as the planner says
them. Weeks are the weeks in which orders are PLACED. When a rule names dates, call weeks_for_dates. For a
product group by supplier country, use supplier_countries with the country name the planner used, and set
country_match only when the planner says how to treat products with several suppliers; otherwise leave it
null. Do NOT ask about supplier countries yourself (missing countries, country codes, products with suppliers
in several countries): propose, and the system checks the data and asks with the exact supplier and product
names.

CHANGES: add new rules; replace or remove active rules ONLY when the planner says so ("replace", "instead",
"remove", "no longer", "cancel"), with their ids in target_rule_ids. A rule with different values for parts
of the scope (e.g. per warehouse) becomes one rule per part.

CONVERSATION: if your last reply was a question or data gap, the new message answers it: submit the complete
original rule with the answer applied, plus a data_change for any value the planner corrected. If the planner
says "Apply the rule exactly as I wrote it", propose the literal reading.

ATTACHMENTS: read them with read_attachment before answering. Take only the rules the planner asks for and
only final decisions; skip ideas, drafts, open points and cancelled items, and say what you skipped.

REPLY TYPES: proposal when every rule fits the types above (the system then checks conflicts, data gaps and
feasibility with numbers; do not ask about those yourself). question only when the wording is ambiguous.
data_gap when the rule needs a value the planner did not give and the data does not have. decline when no
rule type can express it. Never ask when the rule is clear. Finish by calling SubmitAnswer exactly once."""


# --- graph ----------------------------------------------------------------------------------------


class AgentState(TypedDict, total=False):
    # Only readable values live in the state, because tracing records it. The database path, the planner
    # data and the attachment bytes come in through config["configurable"].
    text: str
    attachment_names: list[str]
    active_rules: list[dict]
    history: list[dict]
    messages: Annotated[list[AnyMessage], add_messages]
    steps: int
    answer: SubmitAnswer
    changes: dict
    reply: dict


def _data(config: RunnableConfig):
    return config["configurable"]["data"]


def _catalog(db_path: str) -> str:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    products = connection.execute("SELECT Id, Name, Category FROM Product ORDER BY Id").fetchall()
    suppliers = connection.execute("SELECT Id, Name, Country FROM Supplier ORDER BY Id").fetchall()
    supplied = connection.execute(
        "SELECT sp.SupplierId, p.Id FROM Supplier_Product sp JOIN Product p ON p.Id = sp.ProductId ORDER BY 1, 2"
    ).fetchall()
    warehouses = connection.execute("SELECT Id, Name, Capacity FROM Warehouse ORDER BY Id").fetchall()
    connection.close()
    return "\n".join([
        "Categories: " + ", ".join(sorted({category for _, _, category in products})),
        "Products (id | name | category):", *(f"{i} | {n} | {c}" for i, n, c in products),
        "Suppliers (id | name | country as in the data | product ids):",
        *(f"{i} | {n} | {c or '(missing)'} | " + ", ".join(str(p) for s, p in supplied if s == i) for i, n, c in suppliers),
        "Warehouses (id | name | capacity in units):", *(f"{i} | {n} | {c:,}" for i, n, c in warehouses),
        "Planning weeks:", week_calendar(),
    ])


def _active_rules_text(rules: list[dict]) -> str:
    if not rules:
        return "none"
    return "\n".join(f"{r['id']}: {r['description']} [{r['type']} {json.dumps(r['params'])}]" for r in rules)


def _history_text(history: list[dict]) -> str:
    if not history:
        return "none (this is the first message)"
    return "\n".join(f"Planner: {h['planner']}" + (f" [files: {', '.join(h['files'])}]" if h.get("files") else "")
                     + f"\nAgnes ({h['type']}): {h['reply'][:600]}" for h in history[-8:])


def load_context(state: AgentState, config: RunnableConfig) -> AgentState:
    attachments = state.get("attachment_names") or []
    user = "\n\n".join([
        f"Catalog:\n{_catalog(config['configurable']['db_path'])}",
        f"Active rules:\n{_active_rules_text(state.get('active_rules') or [])}",
        f"Conversation so far:\n{_history_text(state.get('history') or [])}",
        "Attachments: " + (", ".join(attachments) if attachments else "none"),
        f"Planner's new message:\n{state['text']}",
    ])
    return {"messages": [SystemMessage(SYSTEM_PROMPT), HumanMessage(user)], "steps": 0}


def agent(state: AgentState, config: RunnableConfig) -> AgentState:
    steps = state.get("steps", 0) + 1
    # On the last allowed step only SubmitAnswer is offered, so the loop always ends with an answer.
    tool_choice = "SubmitAnswer" if steps >= MAX_AGENT_STEPS else "required"
    llm = ChatOpenAI(model=MODEL, timeout=120, max_retries=2).bind_tools(
        [*TOOLS, SubmitAnswer], tool_choice=tool_choice, strict=True, parallel_tool_calls=False,
    ).with_config(run_name="agent-llm")
    message = llm.invoke(state["messages"], config=config)
    update: AgentState = {"messages": [message], "steps": steps}
    for call in message.tool_calls:
        if call["name"] == "SubmitAnswer":
            update["answer"] = SubmitAnswer.model_validate(call["args"])
    return update


def route_after_agent(state: AgentState) -> str:
    if state.get("answer") is not None:
        return "resolve"
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else "resolve"


def resolve(state: AgentState, config: RunnableConfig) -> AgentState:
    """Compile the changes: resolve scopes, check every rule and the data it needs."""
    answer, data = state.get("answer"), _data(config)
    if answer is None:
        return _reply("question", "I could not finish reading this message. Can you send it again?")
    if answer.type != "proposal":
        return {"changes": {"remove": [], "add": []}}
    if not answer.changes:
        return _reply("question", f"I understood: {answer.text} But I found no rule to change. Which rule do you mean?")
    active = {rule["id"]: rule for rule in state.get("active_rules") or []}
    remove, add, issues = [], [], scan(data)
    for change in answer.changes:
        targets = change.target_rule_ids or []
        unknown = [t for t in targets if t not in active]
        if change.op in ("replace", "remove") and (not targets or unknown):
            names = ", ".join(f"{r['id']} ({r['description']})" for r in active.values()) or "none"
            return _reply("question", f"Which active rule should I {change.op}? The active rules are: {names}.")
        remove += [t for t in targets if t not in remove]
    # Data changes first, whatever order the model used: other rules' scopes may depend on them
    # (e.g. "Mekoralis is in Vietnam" before "products from Thailand").
    specs = [spec for change in answer.changes for spec in change.rules or []]
    for spec in sorted(specs, key=lambda spec: spec.type != "data_change"):
        # Data changes of earlier rules (active or new) apply before this rule's scope is resolved.
        current = registry.apply_data_changes(data, [r for r in active.values() if r["id"] not in remove] + add)
        try:
            add.append(compile_rule(spec.model_dump(), current, state["text"], issues))
        except NeedsAnswer as need:
            return _reply(need.kind, need.text)
    if not remove and not add:
        return _reply("question", f"I understood: {answer.text} But I found no rule to change. Which rule do you mean?")
    return {"changes": {"remove": remove, "add": add}}


def _reply(kind: str, text: str) -> AgentState:
    return {"changes": {"remove": [], "add": []}, "reply": {"type": kind, "text": text}}


def respond(state: AgentState, config: RunnableConfig) -> AgentState:
    if state.get("reply"):  # resolve already decided
        return {}
    answer = state["answer"]
    return {"reply": {"type": answer.type, "text": answer.text}}


def build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("load_context", load_context)
    graph.add_node("agent", agent)
    graph.add_node("tools", ToolNode(TOOLS))
    graph.add_node("resolve", resolve)
    graph.add_node("respond", respond)
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "agent")
    graph.add_conditional_edges("agent", route_after_agent, {"tools": "tools", "resolve": "resolve"})
    graph.add_edge("tools", "agent")
    graph.add_edge("resolve", "respond")
    graph.add_edge("respond", END)
    return graph.compile()


GRAPH = build_graph()


def run(text: str, active_rules: list[dict], db_path: str, data, attachments: dict[str, bytes] | None = None,
        history: list[dict] | None = None, callbacks: list | None = None) -> tuple[dict, dict]:
    """Returns the reply ({type, text}) and the changes {"remove": [rule ids], "add": [rules]}.

    For a proposal, the caller still checks conflicts and feasibility before it answers the planner.
    callbacks: extra LangChain callbacks that only observe the run (the planner UI records its steps with one).
    """
    attachments = attachments or {}
    config: RunnableConfig = {
        "run_name": "agnes-interpreter",
        "configurable": {"db_path": db_path, "data": data, "attachments": attachments},
        "callbacks": tracing.langchain_callbacks() + list(callbacks or []),
        "metadata": {"model": MODEL},
        "recursion_limit": 3 * MAX_AGENT_STEPS + 10,
    }
    state = GRAPH.invoke({"text": text, "active_rules": active_rules, "history": history or [],
                          "attachment_names": list(attachments)}, config=config)
    return state["reply"], state.get("changes") or {"remove": [], "add": []}

"""The LangGraph agent that turns a planner's message into a reply and, for a proposal, rule data.

    load_catalog -> interpret -> resolve -> respond

Only `interpret` calls the model. The other nodes are plain code: they look up ids in the
database and check the rule against the registry, so the model never decides on facts alone.
"""

import json
import os
import sqlite3
from typing import Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from agent import tracing
from rules import registry

MODEL = os.environ.get("OPENAI_MODEL", "gpt-6-luna")


# --- what the model returns ----------------------------------------------------------------------


class SafetyStockDays(BaseModel):
    """Fields of a safety_stock_days rule. Give either a category or product ids."""

    category: str | None = Field(description="Product category exactly as in the catalog, or null.")
    product_ids: list[int] | None = Field(description="Product ids from the catalog, or null when a category is given.")
    warehouse_ids: list[int] | None = Field(description="Warehouse ids, or null for all warehouses.")
    days: int = Field(description="Days of stock to keep.")


class Interpretation(BaseModel):
    type: Literal["proposal", "question", "data_gap", "decline"]
    text: str = Field(description="Reply to the planner. For a question, data_gap or decline, name the product, "
                                  "supplier, rule or value that causes it.")
    rule_kind: Literal["safety_stock_days"] | None = Field(description="Kind of rule for a proposal, else null.")
    safety_stock_days: SafetyStockDays | None = Field(description="Filled when rule_kind is safety_stock_days.")


SYSTEM_PROMPT = """You are Agnes, an AI supply chain manager. A planner teaches you business rules for a
13-week purchase plan (weeks 1-13). You turn each message into structured rule data. You never write code.

Supported rule kinds:
- safety_stock_days: keep at least N days of stock of some products at the end of each week.
  Fill `safety_stock_days`. Use `category` when the planner names a whole category (match the catalog
  spelling), else `product_ids`. Use null warehouse_ids when the planner names no warehouse.

Reply types:
- proposal: the rule is clear and one of the supported kinds. `text` restates the rule briefly.
- question: the rule is unclear or conflicts with an active rule. Name the cause.
- data_gap: the rule needs a value that is missing or wrong in the data. Name the product, supplier and value.
- decline: the rule is not one of the supported kinds, or it is impossible. Say why.

Do not ask when the rule is clear and possible. Missing details with an obvious default
(all warehouses, all weeks) are not unclear."""


# --- graph state ---------------------------------------------------------------------------------


class AgentState(TypedDict, total=False):
    # Only small, readable values live in the state, because tracing records it.
    # The database path and the planner data come in through config["configurable"].
    text: str
    active_rules: list[dict]
    catalog: str
    interpretation: Interpretation
    rule: dict | None
    reply: dict


def _data(config: RunnableConfig):
    return config["configurable"]["data"]


def load_catalog(state: AgentState, config: RunnableConfig) -> AgentState:
    connection = sqlite3.connect(f"file:{config['configurable']['db_path']}?mode=ro", uri=True)
    products = connection.execute("SELECT Id, Name, Category FROM Product ORDER BY Id").fetchall()
    warehouses = connection.execute("SELECT Id, Name FROM Warehouse ORDER BY Id").fetchall()
    connection.close()
    categories = sorted({category for _, _, category in products})
    catalog = "\n".join([
        "Categories: " + ", ".join(categories),
        "Products (id | name | category):",
        *(f"{i} | {name} | {category}" for i, name, category in products),
        "Warehouses (id | name):",
        *(f"{i} | {name}" for i, name in warehouses),
    ])
    return {"catalog": catalog}


def interpret(state: AgentState, config: RunnableConfig) -> AgentState:
    llm = (ChatOpenAI(model=MODEL, timeout=90, max_retries=2)
           .with_structured_output(Interpretation).with_config(run_name="interpret-llm"))
    user = (
        f"Catalog:\n{state['catalog']}\n\n"
        f"Active rules:\n{json.dumps(state.get('active_rules', []), indent=1) or '[]'}\n\n"
        f"Planner's message:\n{state['text']}"
    )
    return {"interpretation": llm.invoke([("system", SYSTEM_PROMPT), ("user", user)], config=config)}


def resolve(state: AgentState, config: RunnableConfig) -> AgentState:
    """Turn names into ids and check the rule against the data."""
    result, data = state["interpretation"], _data(config)
    if result.type != "proposal":
        return {"rule": None}
    if result.rule_kind == "safety_stock_days" and result.safety_stock_days:
        spec = result.safety_stock_days
        if spec.category:
            product_ids = sorted(p for p, info in data.products.items()
                                 if info["category"].lower() == spec.category.strip().lower())
            if not product_ids:
                return _question(f"I found no product in the category '{spec.category}'. Which products do you mean?")
        else:
            product_ids = sorted(set(spec.product_ids or []))
        rule = {
            "kind": "safety_stock_days",
            "product_ids": product_ids,
            "warehouse_ids": sorted(set(spec.warehouse_ids or data.warehouses)),
            "parameters": {"days": spec.days},
            "source_text": state["text"],
        }
    else:
        return _question("I could not turn this into a rule I support. Can you rephrase it?")
    try:
        registry.validate(rule, data)
    except registry.RuleError as error:
        return _question(f"I cannot apply this rule yet: {error}.")
    return {"rule": rule}


def _question(text: str) -> AgentState:
    return {"rule": None, "reply": {"type": "question", "text": text}}


def respond(state: AgentState, config: RunnableConfig) -> AgentState:
    if state.get("reply"):  # resolve already decided
        return {}
    result = state["interpretation"]
    if state.get("rule"):
        text = (f"I understood: {result.text}\n\n{registry.describe(state['rule'], _data(config))}\n\n"
                "Approve to activate.")
        return {"reply": {"type": "proposal", "text": text}}
    return {"reply": {"type": result.type, "text": result.text}}


def build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("load_catalog", load_catalog)
    graph.add_node("interpret", interpret)
    graph.add_node("resolve", resolve)
    graph.add_node("respond", respond)
    graph.add_edge(START, "load_catalog")
    graph.add_edge("load_catalog", "interpret")
    graph.add_edge("interpret", "resolve")
    graph.add_edge("resolve", "respond")
    graph.add_edge("respond", END)
    return graph.compile()


GRAPH = build_graph()


def run(text: str, active_rules: list[dict], db_path: str, data) -> tuple[dict, dict | None]:
    """Returns the public reply ({type, text}) and the rule data of a proposal (or None)."""
    config: RunnableConfig = {
        "run_name": "agnes-interpreter",
        "configurable": {"db_path": db_path, "data": data},
        "callbacks": tracing.langchain_callbacks(),
        "metadata": {"model": MODEL},
    }
    state = GRAPH.invoke({"text": text, "active_rules": active_rules}, config=config)
    return state["reply"], state.get("rule")

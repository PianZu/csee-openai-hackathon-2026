"""Run the verified interpreter as the planning workflow's LangGraph node."""

from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from interpreter import interpret_message


class InterpretationState(TypedDict, total=False):
    text: str
    db_path: str | Path
    attachments: list[dict] | None
    clarification: list[dict] | None
    corrections: list[dict] | None
    active_rules: list[dict] | None
    result: dict


def _interpret(state: InterpretationState) -> dict:
    return {
        "result": interpret_message(
            state["text"], state["db_path"],
            attachments=state.get("attachments"),
            clarification=state.get("clarification"),
            corrections=state.get("corrections"),
            active_rules=state.get("active_rules"),
        )
    }


builder = StateGraph(InterpretationState)
builder.add_node("interpret_and_compile", _interpret)
builder.add_edge(START, "interpret_and_compile")
builder.add_edge("interpret_and_compile", END)
workflow = builder.compile()


def interpret(text: str, db_path: str | Path, **context) -> dict:
    # LangGraph callbacks can capture the graph's full state. Keep planner text,
    # attachments and compiled rules out of the graph trace by using service spans.
    return workflow.invoke({"text": text, "db_path": db_path, **context})["result"]

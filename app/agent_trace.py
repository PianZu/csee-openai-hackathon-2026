"""Records what the agent does during one message, for the planner UI: each model call, each tool call and
the step that matches names to the data. It only observes the run (a LangChain callback) and changes nothing.

Events are plain dicts appended to a list while the run goes on, so the UI can show them live:
    {"kind": "context" | "llm" | "tool" | "resolve", "started": t, "ended": t | None, ...}
"""

import json
import threading
import time

from langchain_core.callbacks import BaseCallbackHandler

MAX_TEXT = 40_000  # enough for any planning document; keeps the UI state small


def _text(value) -> str:
    content = getattr(value, "content", value)
    if not isinstance(content, str):
        try:
            content = json.dumps(content, default=str, ensure_ascii=False)
        except (TypeError, ValueError):
            content = str(content)
    return content if len(content) <= MAX_TEXT else content[:MAX_TEXT] + "\n… (cut for the view)"


def _plain(value):
    """JSON-safe copy (pydantic models, sets and the like become dicts, lists and strings)."""
    return json.loads(json.dumps(value, default=lambda o: o.model_dump() if hasattr(o, "model_dump") else str(o)))


class RunRecorder(BaseCallbackHandler):
    raise_error = False  # a problem in the recorder must never stop the agent

    def __init__(self, events: list):
        self.events = events
        self.open: dict = {}
        self.resolve_runs: set = set()
        self.lock = threading.Lock()

    def _start(self, run_id, **event) -> dict:
        event |= {"started": time.time(), "ended": None}
        with self.lock:
            self.events.append(event)
            self.open[run_id] = event
        return event

    def _end(self, run_id, **fields) -> dict | None:
        with self.lock:
            event = self.open.pop(run_id, None)
        if event is not None:
            event.update(fields, ended=time.time())
        return event

    # --- the model ----------------------------------------------------------------------------------
    def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        calls = sum(1 for e in self.events if e["kind"] == "llm")
        if calls == 0 and messages:
            # The exact context the model gets: the instructions and the planner data of this message.
            given = [{"role": m.type, "content": _text(m)} for m in messages[0]]
            with self.lock:
                self.events.append({"kind": "context", "messages": given, "started": time.time(), "ended": time.time()})
        model = (metadata or {}).get("ls_model_name") or (serialized or {}).get("kwargs", {}).get("model_name")
        self._start(run_id, kind="llm", number=calls + 1, model=model)

    def on_llm_end(self, response, *, run_id, **kwargs):
        message = None
        try:
            message = response.generations[0][0].message
        except (AttributeError, IndexError):
            pass
        calls = [{"name": c.get("name"), "args": _plain(c.get("args"))} for c in getattr(message, "tool_calls", None) or []]
        usage = getattr(message, "usage_metadata", None) or {}
        self._end(run_id, tool_calls=calls, text=_text(message) if message is not None else "",
                  tokens={"input": usage.get("input_tokens"), "output": usage.get("output_tokens")})

    def on_llm_error(self, error, *, run_id, **kwargs):
        self._end(run_id, error=str(error))

    # --- tools --------------------------------------------------------------------------------------
    def on_tool_start(self, serialized, input_str, *, run_id, inputs=None, **kwargs):
        name = kwargs.get("name") or (serialized or {}).get("name")
        args = _plain(inputs) if inputs else input_str
        self._start(run_id, kind="tool", name=name, args=args)

    def on_tool_end(self, output, *, run_id, **kwargs):
        self._end(run_id, output=_text(output))

    def on_tool_error(self, error, *, run_id, **kwargs):
        self._end(run_id, error=str(error))

    # --- the step that matches names to the data (plain code, no model) ------------------------------
    def on_chain_start(self, serialized, inputs, *, run_id, metadata=None, **kwargs):
        if kwargs.get("name") == "resolve" and (metadata or {}).get("langgraph_node") == "resolve":
            self.resolve_runs.add(run_id)
            self._start(run_id, kind="resolve")

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        if run_id in self.resolve_runs:
            outputs = outputs if isinstance(outputs, dict) else {}
            self._end(run_id, changes=_plain(outputs.get("changes")), reply=_plain(outputs.get("reply")))

    def on_chain_error(self, error, *, run_id, **kwargs):
        if run_id in self.resolve_runs:
            self._end(run_id, error=str(error))

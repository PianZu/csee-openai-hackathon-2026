"""Optional Langfuse tracing.

Tracing is on only when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set (docker-compose.yml sets them
for the local Langfuse). Without them, as in the final test, nothing is imported and every helper is a no-op.

Trace layout:
    agnes-message (agent)
      ├─ interpret-and-compile → openai-rule-interpretation (generation, token usage)
      └─ cp-sat-solve (candidate optimization or feasibility diagnosis)
    agnes-approve (chain)            approved cost, order count and rule IDs
All calls between two resets share a session ID. The live traces record statuses, model usage, and
solver metrics without recording planner messages or attachments.
"""

import contextlib
import os

ENABLED = bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))

if ENABLED:
    from langfuse import get_client, propagate_attributes
    from langfuse.langchain import CallbackHandler


class _NoObservation:
    def update(self, **kwargs) -> None:
        pass


@contextlib.contextmanager
def observe(name: str, *, as_type: str = "span", input=None, metadata=None, session_id: str | None = None,
            trace_name: str | None = None):
    """Open an observation. With `trace_name`, it is the root of a new trace in the given session."""
    if not ENABLED:
        yield _NoObservation()
        return
    with get_client().start_as_current_observation(name=name, as_type=as_type, input=input, metadata=metadata) as obs:
        if trace_name:
            with propagate_attributes(session_id=session_id, trace_name=trace_name, tags=["agnes"]):
                yield obs
        else:
            yield obs


def langchain_callbacks() -> list:
    """Callbacks for a LangGraph/LangChain run: they nest the graph under the current observation."""
    return [CallbackHandler()] if ENABLED else []


def flush() -> None:
    if ENABLED:
        get_client().flush()

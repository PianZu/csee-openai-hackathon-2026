"""Optional Langfuse tracing.

Tracing is on only when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set (docker-compose.yml sets them
for the local Langfuse). Without them, as in the final test, nothing is imported and every helper is a no-op.

Trace layout of one call:
    agnes-message (agent)            input: planner text + file names, output: reply + rule data
      └─ LangGraph run: load_catalog → interpret (ChatOpenAI generation) → resolve → respond
    agnes-approve (chain)            input: pending rule, output: plan summary
      └─ cp-sat-solve (span)         rules, solver status, cost, order lines, seconds
All calls between two resets share one session id, so a test case shows up as one Langfuse session.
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

# Legacy core (LangGraph)

This folder holds the first core of the service. It is kept only for reference and rollback.

**Production does not use this code.** The production service is Agnes in `app/`. The Dockerfile starts it with
`python -m app.main`, and nothing in `app/` imports from `legacy/`. The Docker image excludes this folder
(see `.dockerignore`).

## Contents

| Path | What it does |
|---|---|
| `app_server.py` | The old service: the six interface calls on port 8000, plus the planner UI. Entry point. |
| `app_insights.py` | Read-only plan and proposal views for the planner UI of `app_server.py`. |
| `app_agent_trace.py` | Records the steps of the LangGraph agent for the UI (a LangChain callback handler). |
| `agent/` | The LangGraph agent (`graph.py`), its tools, attachment reading and Langfuse tracing. |
| `rules/` | The general rule engine: rule spec compilation, scope resolution, data-quality checks, feasibility checks. |
| `interpreter/` | The first interpreter (one OpenAI call) and attachment extraction. `service_skeleton/server.py` uses it. |

`agent`, `rules` and `interpreter` stay top-level packages. Each entry script puts `legacy/` first on
`sys.path`. This order is necessary: `planner/rules.py` also has the module name `rules`.

These scripts outside this folder use the legacy core and add `legacy/` to `sys.path` themselves:
`service_skeleton/server.py`, `evals/golden_rules.py`, `evals/extra/build_cases.py`, `tests/eval_interpreter.py`,
`tests/eval_replay.py` and `tests/test_interpreter.py`.

## Run it

Run these commands from the repository root:

```bash
pip install -r requirements-langgraph.txt     # langgraph, langchain, langfuse and the planner packages
export OPENAI_API_KEY=...                     # OPENAI_MODEL is optional (default gpt-6-luna)
python legacy/app_server.py                   # service on :8000 (PORT and DB_PATH are optional)
python tests/run_tests.py --url http://localhost:8000
```

Tracing to Langfuse is on only when `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are set.

## Rollback

To roll back production to this core, use commit `fccc471`. That commit is the `main` build with the LangGraph
core, and [tests_core/core-selection.md](../tests_core/core-selection.md) names it as the rollback point. The same
file records the comparison that replaced this core with Agnes. Do not start `legacy/app_server.py` from the current Dockerfile: the image does not contain
`legacy/` and does not install `requirements-langgraph.txt`.

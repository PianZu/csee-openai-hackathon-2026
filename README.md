# CSEE x OpenAI Hackathon 2026: Spherecast Challenge

Our entry for **"Can Your AI Manage a Supply Chain with All Its Rules?"** by Spherecast: an AI system that learns business rules from a planner in plain language, stores them as data, and applies them to the purchase plan, or asks or declines when it should.

> The production service uses LangGraph and the verified rule interpreter with optional Langfuse tracing. See the [evaluation and demo handoff](docs/spherecast/HANDOFF.md).

## Repository layout

| Path | What it is |
|---|---|
| `Dockerfile` | Starts the system on port 8000. The final test builds and runs it. |
| `INTERFACE.md` | The fixed interface of the final test: six HTTP calls, case format, scoring |
| `app/server.py` | Production HTTP entry point for the planning workflow |
| `service_skeleton/` | Shared HTTP lifecycle, candidate solving, and approval |
| `planner/` | Planning program: basic plan with the CP-SAT solver |
| `data/db.sqlite` | The dataset (30 products, 6 suppliers, 2 warehouses, 13 weeks) |
| `tests/` | Checker and test script from the kit, the same programs the final test uses |
| `examples/cases/` | 17 example cases across all five levels, `examples/documents/` their attachments |
| `bonus/` | Material for bonus tracks A and B |
| `docs/` | Challenge brief, kickoff slides, starter kit README and our summary |

## Quick start

Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Basic plan and check (about 1 minute):

```bash
python planner/planner.py --db data/db.sqlite --out plan.json
python tests/checker.py --db data/db.sqlite --plan plan.json
```

Run the service and the example cases (second terminal):

```bash
python app/server.py
python tests/run_tests.py --url http://localhost:8000
```

For a targeted live regression, use the isolated eval launcher with `OPENAI_API_KEY` exported:

```bash
PYTHONPATH=. python tests/eval_interpreter.py --all-examples --only ex-01 --cache-dir /tmp/spherecast-solver-replay
```

Omit `--only` to run the full suite. The optional cache reuses conclusive solver results for identical data, compiled rules, and solver code. Each interpreter request still goes to the model. For an uncached benchmark, omit `--cache-dir`. The report separates rule and workflow correctness from the official score, which also includes plan cost.

Set `PLAN_USE_PRIOR_HINT=1` to benchmark using the approved plan as a CP-SAT starting hint. The hint guides the search and can be discarded when rules change. Solver replay keys include the hint input so warm-start and cold results stay reproducible.

With Docker and the limits of the final test:

```bash
docker build -t team .
docker run -p 8000:8000 --cpus=4 --memory=6g -e OPENAI_API_KEY=$OPENAI_API_KEY team
```

Open **http://localhost:8000/** for the planner chat. When running with Docker Compose, use **http://localhost:8080/** by default. The chat shares the same planning session as the API, so avoid running the eval against the demo instance.

The system reads the OpenAI key only from `OPENAI_API_KEY`. Never commit a key.

## Documentation

- [`docs/spherecast/SUMMARY.md`](docs/spherecast/SUMMARY.md): what we have to build, rules, scoring. Start here.
- [`docs/spherecast/STARTER_KIT.md`](docs/spherecast/STARTER_KIT.md): data model, how the basic plan works, definitions the checker uses
- [`INTERFACE.md`](INTERFACE.md): the API contract and scoring details

## Deliverables

- [Evaluation results](docs/spherecast/HANDOFF.md#verified-results) cover all 17 cases and record the official score of **99.55%**.
- [Decision log](docs/spherecast/HANDOFF.md#decisions) records the main design choices and alternatives.
- [Demo script](docs/spherecast/HANDOFF.md#demo-script) walks through clarification, approval, and a capacity override.

Presentation pending.

# CSEE x OpenAI Hackathon 2026: Spherecast Challenge

Our entry for **"Can Your AI Manage a Supply Chain with All Its Rules?"** by Spherecast: an AI system that learns business rules from a planner in plain language, stores them as data, and applies them to the purchase plan, or asks or declines when it should.

> Status: the production service is Agnes in `app/` (chosen in [`tests_core/core-selection.md`](tests_core/core-selection.md)). The earlier LangGraph core (`agent/`, `interpreter/`, `rules/`, `app/server.py`) stays in the repository but is not used in production; install its packages with `requirements-langgraph.txt`. Rollback commit: `fccc471`.

## Repository layout

| Path | What it is |
|---|---|
| `Dockerfile` | Starts the system on port 8000 (`python -m app.main`). The final test builds and runs it. |
| `app/` | Agnes: the service, the rule model, the rule engine and the planning model |
| `tests_core/` | Unit tests (`pytest tests_core`), hold-out cases and the core-selection record |
| `INTERFACE.md` | The fixed interface of the final test: six HTTP calls, case format, scoring |
| `app/web/`, `app/ui.py` | Planner UI at `/`, served by `app.main`. `app/ui.py` builds its read-only view `GET /ui/state` from the agent's state; the six calls do not depend on it. Includes the panel for the habits found in the planner log (bonus track A) |
| `service_skeleton/` | Minimal service from the kit that speaks the interface (no AI yet) |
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
pip install -r requirements.txt     # the same packages as the Docker image
```

Basic plan and check (about 1 minute):

```bash
python planner/planner.py --db data/db.sqlite --out plan.json
python tests/checker.py --db data/db.sqlite --plan plan.json
```

Run the service and the example cases (second terminal):

```bash
python -m app.main
python tests/run_tests.py --url http://localhost:8000
```

The service starts on port 8000. When the basic plan is ready, open the planner UI at http://localhost:8000/.

With Docker and the limits of the final test:

```bash
docker build -t team .
docker run -p 8000:8000 --cpus=4 --memory=6g -e OPENAI_API_KEY=$OPENAI_API_KEY team
```

The system reads the OpenAI key only from `OPENAI_API_KEY`. Never commit a key.

Before a push to main, check the judge build without a key (about 4 minutes, needs Docker):

```bash
scripts/check_judge_build.sh
```

It builds the root `Dockerfile`, checks the image (imports, data files, no secret files), runs it with a copy of
the database and the limits of the final test, loads the planner UI, and runs one Track A finding through
propose → unchanged → approve → reset.

## Documentation

- [`docs/spherecast/SUMMARY.md`](docs/spherecast/SUMMARY.md): what we have to build, rules, scoring. Start here.
- [`docs/spherecast/STARTER_KIT.md`](docs/spherecast/STARTER_KIT.md): data model, how the basic plan works, definitions the checker uses
- [`INTERFACE.md`](INTERFACE.md): the API contract and scoring details

## Deliverables

- Evaluation: [`docs/EVALUATION.md`](docs/EVALUATION.md) (results per level, cost and time per rule, known failures)
- Decision log: [`docs/DECISIONS.md`](docs/DECISIONS.md)
- Core selection: [`tests_core/core-selection.md`](tests_core/core-selection.md) (why this core ships, release gates, rollback)
- Presentation: to be added.

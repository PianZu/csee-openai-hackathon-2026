# CLAUDE.md

Repository for the CSEE x OpenAI Hackathon 2026 (Munich, 11–13 Dec 2026). Our team works on the **Spherecast** challenge: teach Agnes, an AI supply chain manager, new business rules in plain language, store them as data, and apply them to the purchase plan.

## Read first

- **[`docs/spherecast/SUMMARY.md`](docs/spherecast/SUMMARY.md)** before working on anything: goal, ground rules, levels, starter kit, interface, scoring, deliverables.
- [`docs/spherecast/STARTER_KIT.md`](docs/spherecast/STARTER_KIT.md) for the data model and the exact definitions the checker uses (days of stock, safety stock, max stock, spend, months). Rule logic must match these definitions exactly.
- [`INTERFACE.md`](INTERFACE.md) for the six HTTP calls, the case format and scoring.
- The PDFs in `docs/spherecast/` are the raw originals. Overview of all docs: [`docs/README.md`](docs/README.md).

## Repository layout

The repo root is the starter kit, which we build on. The final test runs `docker build` on the root `Dockerfile`.

- `service_skeleton/`: service that speaks the interface, `planner/`: CP-SAT planning program, `data/db.sqlite`: dataset
- `tests/`: checker and test script, identical to the ones in the final test
- `examples/cases/`: 17 example cases, `examples/documents/`: their attachments, `bonus/`: bonus track material

## Commands

```bash
pip install -r planner/requirements.txt
python planner/planner.py --db data/db.sqlite --out plan.json      # basic plan, ~1 min
python tests/checker.py --db data/db.sqlite --plan plan.json        # check a plan
python service_skeleton/server.py                                   # service on :8000
python tests/run_tests.py --url http://localhost:8000               # run the example cases
docker build -t team . && docker run -p 8000:8000 --cpus=4 --memory=6g -e OPENAI_API_KEY=$OPENAI_API_KEY team
```

## Non-negotiables

- Rules are data. The AI must not write or run new code for a rule; read-only queries are allowed.
- Same rules + same data → same plan (reproducible).
- Nothing goes live without planner approval: `GET /plan` must not change before `POST /approve`.
- Never return a wrong plan as if it were correct: ask about unclear or conflicting rules, report missing data, decline impossible rules. But don't ask or decline when a rule is clear and possible.
- Only OpenAI models, key only from `OPENAI_API_KEY`. Never commit a key.
- Respect the limits: 4 CPUs, 6 GB, 5 min per call, 120 min for all cases.

## Working rules

- Don't edit `tests/`, `examples/`, `data/db.sqlite`, `INTERFACE.md` or the files in `docs/` except `SUMMARY.md`. They mirror what the final test uses.
- `data/db.sqlite` is writable at runtime. Don't commit runtime changes to it.

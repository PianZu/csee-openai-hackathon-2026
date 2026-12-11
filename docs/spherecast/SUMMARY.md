# Spherecast — Teach Agnes Business Rules (Summary)

Condensed briefing for humans and AI agents. Sources: `challenge.md` (same text as `challenge.pdf`), `CSEE x Spherecast Challenge Kickoff.pdf`, the starter kit (`STARTER_KIT.md`, `/INTERFACE.md`). The raw files remain the source of truth. For the data model and the exact definitions the checker uses, read `STARTER_KIT.md`; for the API and scoring details, read `/INTERFACE.md`.

## Goal in one sentence

Build the part of Agnes (Spherecast's AI supply chain manager) that lets a planner state a business rule in plain language, stores it as **data**, checks it, and makes the purchase plan obey it at the lowest cost, or honestly asks or declines when it cannot.

## About Spherecast (context)

- YC S24, ~10 people, New York. Forecasts demand and plans purchasing, production and logistics for consumer goods (CPG) brands.
- Five layers: data infrastructure → forecasting → real-time optimization (Gurobi) → simulation → **Agnes, the AI layer**. This challenge is "a small layer 05 on top of a solver that we give you".
- Problem: rules live in emails, PDFs, spreadsheets and heads. Example from the kit: a supplier email saying the Kassel plant is closed 25 Jan – 7 Feb 2027 → no orders in weeks 4–5.

## Hard constraints (ground rules)

- **Rules are data.** The AI saves each rule as a data entry (e.g. JSON). Code written *before* the test interprets it. The AI may **not** generate and run code for a rule; read-only data queries are fine.
- **Rules stay active.** A new rule replaces an older one only if the planner says so. If two rules cannot both hold, ask.
- **Reproducible.** Same rules + same data → same plan.
- **Approval first.** Propose, then wait for planner approval (the test script plays the planner and approves).
- **No code changes during the final test**, by you or your AI.

## The pipeline to build

1. **Understand** a rule from a sentence or buried in a long document (email, PDF, meeting notes).
2. **Represent** it as data built from general, composable parts. *This representation is the central design decision.*
3. **Check** it against the data and all active rules.
4. **Apply** it so the plan obeys it at lowest cost.
5. **Explain** which orders changed, by how much, at what cost, and because of which rule.
6. **Recognize limits:** ask if unclear or conflicting, decline if unsupported.
7. **Handle imperfect data:** if a rule depends on a missing or wrong value (e.g. supplier without country, missing lead time), report it or create an alert; never guess or silently skip. Gaps no active rule needs must not block the plan.

## Five difficulty levels

| Level | Difficulty | Example |
|---|---|---|
| 1 Simple | One rule, one group | 30 days safety stock for all drinks |
| 2 Combined | Conditions, timing, exceptions; replace/remove | Order from Supplier A only every 2nd week from week 1, except products with < 10 days of stock |
| 3 Documents | Rule hidden in long text | One relevant sentence in an email thread or policy PDF |
| 4 Difficult | Unclear, conflicting, impossible, missing data → **ask, don't guess** | Max 14 days of stock while a 45-day safety stock is active |
| 5 New concept | Something the data model doesn't have → **tests your design** | Coconut harvest caps Supplier C at 3,000 units this quarter; buy the rest elsewhere |

No team is expected to solve every level-5 case.

## Starter kit (in this repo)

| Path | What it is |
|---|---|
| `data/db.sqlite` | SQLite dataset: 30 products, 6 suppliers, 45 supplier-product pairs, 2 warehouses (Hamburg, Munich), 5 retailers, 612 past/open order lines, 1,950 forecast rows. Weeks 1–13 of 2027 (week 1 = Mon 4 Jan 2027). Has undisclosed gaps and errors. No rules table: you may add tables. |
| `planner/planner.py` | CP-SAT model for the basic plan, no custom rules. Fixed solver settings → deterministic. You may extend, rewrite or replace it. |
| `tests/checker.py` | Checks a plan and computes its cost. The final test uses it. |
| `tests/run_tests.py` | Plays the planner against your service and scores it. The final test uses it. |
| `tests/scoring.json` | Scoring constants |
| `examples/cases/ex-01..17.json` | 17 example cases, all five levels, plus the long 10-turn case `ex-16` |
| `examples/documents/` | Level-3 attachments: `.eml`, `.pdf`, `.txt`, `.csv` |
| `service_skeleton/server.py`, `Dockerfile` | Minimal service without AI that speaks the interface (declines everything) |
| `bonus/` | Track A: `suggestion_log.csv` (2 years of planner overrides). Track B: news items + one prepared reply per supplier |

Total cost the solver minimizes: **purchase + order cost + storage + shortage − value of remaining stock** (80% of lowest purchase price). Key mechanics: lead time in weeks, minimum order quantity per order line, order cost once per supplier/warehouse/week, warehouse capacity at end of week, open orders fixed. Exact definitions (days of stock, safety stock, max stock, spend, months) are in `STARTER_KIT.md` under "Definitions for Rules". **Our rule interpreter must follow them exactly**, because the checker does.

## Runtime constraints of the final test

- **Only OpenAI models**, key only from `OPENAI_API_KEY`. Allowed models are announced at the start.
- Built from our root `Dockerfile`, port 8000, `DB_PATH` points to a writable `db.sqlite`. Limits: **4 CPUs, 6 GB RAM**. The kit's planner asks for 8 solver workers, so solver runs are slower than on a laptop.
- Ready (`GET /health` = 200) within 5 minutes. Each call within **5 minutes** (`GET /rules` 60 s). **120 minutes total** for all cases.
- A failed or slow call → 0 points for that turn and the rest of the case.

## The interface (six HTTP calls, details in `/INTERFACE.md`)

| Call | Purpose |
|---|---|
| `GET /health` | Ready check |
| `POST /reset` | Delete all rules and answers, restore the data. `GET /plan` then returns the basic plan. |
| `POST /message` | Planner text + optional base64 files → `{type, text}` with `type` ∈ `proposal`, `question`, `data_gap`, `decline` |
| `POST /approve` | Activate the last proposal, re-plan, return `{orders: [...], explanation}` |
| `GET /plan` | Current plan. Must not change before approval. |
| `GET /rules` | Active rules in our own format (not scored; the jury looks at it) |

Order line: `{SupplierId, ProductId, WarehouseId, OrderWeek (1–13, week placed), Quantity}`. Exclude open orders.

In `question` and `data_gap` texts, **name the cause** (product, supplier, rule or value): the test script searches for these words (`mention`), and without them you get only 0.5 points.

## Final test and scoring

Run on unseen rules (about **twice as many cases** as the kit, with other rules and documents). Per rule the system returns a **plan + explanation**, a **question**, or a **decline**. Plans are checked for obeying all active rules and for cost vs. a reference (not line by line).

| Your system | Result |
|---|---|
| Applies the rule correctly | Full points |
| Asks about unclear/conflicting rule, reports missing data, or declines impossible rule | Full points |
| Asks or declines although the rule is clear and possible | No points |
| **Returns a wrong plan as if it were correct** | **Points deducted** |

→ A confident wrong plan is the worst outcome. But over-asking also scores zero.

Exact per-turn scoring from `/INTERFACE.md`: a correct proposal scores **0.7 × share of active rules obeyed + 0.3 × cost score**. The cost score is 1 up to 1% above the reference cost and falls linearly to 0 at 10% above. A plan that breaks the new rule or a basic constraint: −0.5. Changing the plan before approval: −0.5. The long case counts 15% of the total.

## Judging weights

| Criterion | Weight |
|---|---|
| Results on unseen rules | 40% |
| Design and extensibility (composable parts, cheap to add a new concept) | 25% |
| Trustworthiness (explanations, useful questions, honest declines, data gaps reported) | 20% |
| Demo (practical value for a planner) | 15% |

UI polish is not a priority.

## Bonus tracks (optional, pick one, only counts for design, trust, demo)

- **A: Rules nobody wrote down:** mine the planner-override log for patterns (e.g. "always cancel Supplier A in August"), propose them with evidence, never auto-activate.
- **B: External signal → rule:** news item (e.g. poor sugar harvest) → warn planner → draft supplier inquiries (drafts only, never send to real addresses) → read prepared replies → extract constraints (e.g. "max 100 t/month") → propose as rules.

## Deliverables

- Working prototype behind the final-test interface, plus a simple way to talk to it (e.g. chat).
- Own evaluation: test method, results per level, typical cost and latency per rule, known failures.
- One-page decision log: main decisions, rejected alternatives, why.
- Presentation (incl. bonus track if chosen).
- **Hand in one link to your Git repository.** If it is private, give read access to the account Spherecast names. At the code freeze they test the newest commit of the default branch.
- Evaluation, decision log and presentation go into the repo; the root README must say where they are. Never commit an API key.

Frameworks, architecture, rule format and solver are free. **Models are not: only OpenAI models in the final test.** Coding agents are allowed, but every team member must be able to explain the code.

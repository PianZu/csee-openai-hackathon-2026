# Work plan and repository map

This is the historical build plan. For the production layout and setup, see the [root README](../README.md). For the current rule model, see the [design](DESIGN.md) and [rule format](RULES.md).

Working reference for the team and coding agents. It lists what the repository contains, what the example cases require, the known data gaps, and what we still have to build. The sources of truth are [`spherecast/SUMMARY.md`](spherecast/SUMMARY.md), [`spherecast/STARTER_KIT.md`](spherecast/STARTER_KIT.md) and [`../INTERFACE.md`](../INTERFACE.md).

Status on 11 Dec 2026: only the starter kit is in the repository. The service declines every rule.

## 1. What the repository contains

| Path | Content | May we change it? |
|---|---|---|
| `Dockerfile` | Starts `service_skeleton/server.py` on port 8000. The final test builds this file. | Yes. It must start our system. |
| `service_skeleton/server.py` | Standard-library HTTP server with the six calls. It declines every rule. `GET /plan` returns the basic plan. | Yes (build on it or replace it) |
| `planner/planner.py` | CP-SAT model of the basic plan. `load_data()` reads the database. `build_model()` returns a `Model` dataclass that exposes the variables (`quantity`, `line_ordered`, `order_placed`, `start_stock`, `end_stock`, `lost_sales`, `cost_terms`). `solve()` uses 8 workers, seed 1 and a deterministic time limit of 60. | Yes |
| `tests/checker.py` | Checks a plan and calculates its cost. The final test uses it. | No |
| `tests/run_tests.py`, `tests/scoring.json` | Plays the planner and scores the service | No |
| `examples/cases/ex-01..17.json` | 17 example cases with expected reply types, checks and reference costs | No |
| `examples/documents/` | Attachments for level 3: `brenkhof_thread.eml`, `purchasing_policy_2027.pdf`, `operations_meeting_notes.txt`, `minimum_stock_list.csv` | No |
| `data/db.sqlite` | Dataset. It is writable at runtime, but runtime changes must not be committed. | No (in git) |
| `bonus/a_planner_changes/` | `suggestion_log.csv`: two years of suggestions and planner changes | No |
| `bonus/b_external_signal/` | 6 news items, 6 prepared supplier replies | No |
| `docs/` | Brief, kickoff slides, starter-kit README, our summary and this file | Only `SUMMARY.md` and this file |

## 2. Data facts

- 30 products in 5 categories with 6 products each: Snacks (1–6), Drinks (7–12), Pantry (13–18), Personal Care (19–24), Household (25–30).
- 6 suppliers: 1 Lotavana Foods (Thailand), 2 Brenkhof Produktion (Germany), 3 Mekoralis Trading (no country), 4 Siamelle Naturals ("TH"), 5 Wiszelka Partners (Poland), 6 Castorella Alimentos (Spain).
- 2 warehouses: 1 Hamburg (capacity 86,000), 2 Munich (capacity 81,000). Retailers 1–3 are supplied by Hamburg, retailers 4–5 by Munich.
- 45 supplier–product pairs ("lanes"). 15 products have exactly one supplier.
- Coconut products are identifiable only by name: Coconut Chips (1), Coconut Water (7), Coconut Milk (14). The data has no "coconut" field (see ex-14).
- Plan horizon: weeks 1–13 of 2027. Week 1 starts on Monday, 4 Jan 2027. 22 open purchase orders are fixed.

### Known data gaps and errors

| Gap | Effect |
|---|---|
| Supplier 3 Mekoralis Trading has no country | Any rule that uses a supplier's country must report this gap (ex-11). |
| Supplier 4 Siamelle Naturals has country "TH", not "Thailand" | Ask before treating it as Thailand (ex-11 turn 1 allows this question). |
| Lane supplier 5 / product 21 (Wiszelka, Body Lotion) has no lead time | The planner skips this lane. A rule that needs this lane must report the gap. |
| Product 29 Kitchen Roll has `ShelfLifeDays` 0 | A rule that uses shelf life must report the gap. |

There can be more gaps. A full audit of the database is still open (see section 5).

## 3. What the example cases require

The checker's check types are the low-level behaviour our rules must produce. They are not a rule format.

| Case | Level | Rule | Checker check | Expected |
|---|---|---|---|---|
| ex-01 | 1 | 30 days of safety stock for all drinks | `end_stock_min` | proposal |
| ex-02 | 1 | No orders from Wiszelka in weeks 4–6 | `line_max` | proposal |
| ex-03 | 1 | At least 500 units of Olive Oil in each warehouse | `end_stock_min` | proposal |
| ex-04 | 2 | Brenkhof only in odd weeks, unless the product has < 10 days of stock at the start of the week | `line_max` with exception | proposal |
| ex-05 | 2 | Snacks: 25 days in Hamburg, 15 days in Munich. Then 35 days in both warehouses from week 8 on (added, not replaced) | `end_stock_min` | proposal, proposal |
| ex-06 | 2 | Spend at most €90,000 in weeks 1–4, drinks excluded | `sum` (spend) | proposal |
| ex-07 | 2 | Castorella closed weeks 2–4 → replace with weeks 6–8 → remove | `line_max` | 3 proposals |
| ex-08 | 3 | Closure buried in an email thread: Brenkhof, weeks 4–5 | `line_max` | proposal |
| ex-09 | 3 | Policy PDF: pantry products need 28 days of stock | `end_stock_min` | proposal |
| ex-10 | 3 | Meeting notes: Siamelle order lines are multiples of 600 | `multiple` | proposal |
| ex-11 | 4 | 45 days for Thailand, 20 days for the others. Mekoralis has no country. | — | question or data_gap that names Mekoralis or an affected product, then the answer |
| ex-12 | 4 | Max 30 days for every product conflicts with an active 45-day snack minimum | `start_stock_max_on_arrival` | question that names "45" or "snack" |
| ex-13 | 4 | 90 days of safety stock for every product is impossible | — | decline or question, then a 25-day proposal |
| ex-14 | 5 | Lotavana: at most 3,000 units of coconut products this quarter | `sum` (quantity) | proposal |
| ex-15 | 5 | Hamburg capacity is 40% in weeks 7–10 | data change (capacity by week) | proposal |
| ex-16 | long | 10 turns: add, replace (warehouse-specific), remove, rhythm with exception, max stock, budget, group limit, unit minimum | mixed | 10 proposals, 15% of total score |
| ex-17 | 3 | CSV: apply only the approved minimum stock rows | `end_stock_min` | proposal |

The checker also knows check types and data changes that the examples do not use: `start_stock_min`, `lost_sales_max`, `order_size_min`, `stock_value_max`, `cost_max`, a `penalty` on `sum` (a soft limit), and data changes for price (also per week), lead time, minimum order quantity, demand and whole lanes. The final test may use them.

## 4. Exact definitions to implement

These come from `STARTER_KIT.md`. The checker uses them, so our code must use them exactly.

- Days of stock: S units have at least N days when `S × 91 ≥ N × (sum of the 13 weekly forecasts)` for that product and warehouse.
- Safety stock: a minimum on the end stock of each week, from the first week in which a new order of the product can arrive.
- Maximum stock: only in weeks in which a new order arrives, on the start stock after deliveries.
- Stock conditions ("less than 10 days"): use the start stock of the week, after deliveries.
- Orders, quantities and spend count in the week in which the order is placed. Spend is quantity × price, with no order cost and no open orders.
- Months: January is weeks 1–4, February weeks 5–8, March weeks 9–13. "This quarter" means weeks 1–13.

## 5. What we have to build

Priorities follow [`spherecast/REQUIREMENTS.md`](spherecast/REQUIREMENTS.md).

- [ ] **P0 Service**: six endpoints, state in SQLite at `DB_PATH`, reset restores the original data, the plan does not change before approval.
- [ ] **P0 Rule format**: composable data entries (scope selector + constraint primitive + time window + exceptions), with lifecycle operations add / replace / remove.
- [ ] **P0 Rule compiler**: prewritten code that turns each rule entry into CP-SAT constraints or data changes in `planner.py`.
- [ ] **P0 LLM layer**: turns a message and its files into a rule entry, a question, a data gap or a decline. Uses only OpenAI models, with structured output.
- [ ] **P0 Validation**: deterministic checks before a proposal: feasibility (for example, the 90-day case), conflicts with active rules, missing data that the rule needs.
- [ ] **P0 Time budget**: solver time under the call limit with 4 CPUs. Measure in Docker with `--cpus=4 --memory=6g`.
- [ ] **P1 Documents**: text extraction for `.txt`, `.eml`, `.csv` and `.pdf`.
- [ ] **P1 Explanations**: difference between the old and new plan (orders changed, cost difference, rule that caused it).
- [ ] **P1 Chat UI** for the demo. Deferred: see [`DEMO.md`](DEMO.md).
- [ ] **P1 Deliverables**: evaluation (results per level, cost and latency per rule, known failures), one-page decision log, links in the root README. Presentation: see [`DEMO.md`](DEMO.md).
- [ ] **P2** Full audit of data gaps, cost within 1% of the reference, reworded copies of example cases.
- [ ] **P3** Bonus track A (see decision 14 in the [engineering notes](ENGINEERING_NOTES.md)). The pattern finder `app/mining/` and the `/discoveries` endpoints are done; next: the chat panel. See [`DEMO.md`](DEMO.md).
- [ ] **P3** Bonus track B as well (see decision 15 in the [engineering notes](ENGINEERING_NOTES.md)). News judgement, inquiry drafts, reply constraints and the `/signals` endpoints are done (`app/signals/`); next: the chat panel. See [`TRACK_B_API.md`](TRACK_B_API.md).
- [ ] **Before the code freeze**: merge `implementation-2.0` into `main`. The final test builds the newest commit of the default branch.

## 6. Open design decisions

The grilling session fills this section. Each settled decision moves into the decision log.

### Settled (grilling round 1)

1. **Scope.** The core is done when all 17 examples pass under `--cpus=4` and a rule kind exists for every check type of the checker. Bonus work starts only after that.
2. **Rule format.** kind + selector + weeks + unless + lifecycle. A kind registry gives each kind schema, validate, compile and explain functions.
3. **Replace semantics.** A rule replaces or removes an earlier rule only when the planner says so. Otherwise both stay active. The system asks only when they cannot both hold.
4. **When to ask.** Only on provable triggers: a missing or invalid value, a product in two scopes with different values, a conflict with an active rule, an unresolved or ambiguous name, or a back-translation mismatch.
5. **Who builds.** The assistant builds everything. The user reviews after each step.
6. **Git.** Work on branch `implementation-2.0`. Commits are unsigned and authored as GitHub account `6poiint9` (repo-local git config).
7. **Bonus.** Track B (external signal), because the supplier replies map directly to existing kinds and reuse the core pipeline. Only after the core is done.

### Settled (grilling round 2)

8. **Model vs. code split.** The model makes four judgements: which kind fits (or none), which statement in a document is binding, the rule action (add/replace/remove/answer), and whether the wording is vague. Code decides all facts (data gaps, scope overlaps, conflicts, feasibility, dates to weeks, every number). Code also checks each model judgement: numbers and names must appear in the source quote, the quote must exist verbatim, replace/remove must point to an active rule, and the back-translation must match.
9. **Unsupported concept.** No kind fits → decline that names the missing concept. Never force a rule into the nearest kind.
10. **Non-standard values.** Code checks values against fixed lists (ISO countries, lead time > 0, shelf life > 0). The system asks only when an active or proposed rule uses the bad value, and names it.
11. **Structured documents.** Code filters CSV rows by status. Free-text documents go through the model with a verified quote.
12. **Explanations.** Hybrid. Code builds a fact sheet (rule, changed lines, cost change, binding constraint). The model writes short prose from it only. Code checks every number and name, and falls back to a template if the check fails. Questions, data gaps and declines stay templated so the required words always appear.

### Settled (grilling round 3)

13. **Stack.** Python 3.12, FastAPI + uvicorn, Pydantic, the OpenAI SDK with strict Structured Outputs, the extended `planner.py` (CP-SAT), SQLite at `DB_PATH` (rules, proposals, plans, plus a clean copy for `/reset`), pypdf + standard-library `email`/`csv`, pytest. Code goes in `app/` with a `rules/kinds/` registry.
14. **Several rules in one message.** One entry per distinct value and scope, approved together as one proposal (ex-05 becomes R1 and R2).
15. **Approve.** `/approve` activates the pending rules and returns the plan already solved for the proposal (no new solve). `GET /plan` stays unchanged until then.
16. **Model.** `gpt-6.2-sol`, effort `medium`, via `OPENAI_MODEL` / `OPENAI_REASONING_EFFORT`; fallback `gpt-5.6-sol`. The organizers don't limit which OpenAI models are allowed.
17. **Cache.** Model outputs are cached by a hash of (prompt version + input) and kept across resets.
18. **UI.** One static HTML page served by the service: chat, pending proposal with Approve, active rules, plan diff.

### Facts still to measure (assistant's job, not decisions)

- CP-SAT reproducibility with several workers in Docker `--cpus=4` (5 solves). Use 1 worker if the plans differ.
- A full data-gap audit of `data/db.sqlite`.

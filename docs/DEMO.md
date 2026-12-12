# Demo work (deferred)

This file collects the demo work that we put aside so that the team can build a strong core first. The core is the
part that the final test scores: the HTTP interface, the rule engine, the language layer, the validators and the
evaluation. Start the items below only when the core passes all example cases under `--cpus=4 --memory=6g`.

The judging weights for these items: design and extensibility 25%, trustworthiness 20%, demo 15%. None of them is
scored by the final test script.

## 1. Chat UI page

- One static HTML page, served by the same FastAPI service (for example at `GET /`).
- Panels: chat (text + file upload), the pending proposal with an **Approve** button, the active rules (from
  `GET /rules`), and the plan difference (changed order lines, cost change).
- It uses only the six interface calls, so it cannot change behavior that the final test sees.
- UI polish is not scored. Keep it small.

## 2. Model-written explanation prose (hybrid explanations)

The core returns template explanations that code builds from a fact sheet. The deferred upgrade:

1. Code builds the fact sheet (already in the core): the rule, the changed lines (old → new quantity), supplier
   switches, the cost change and the binding constraint.
2. The model writes 3 to 6 sentences that use only the fact sheet.
3. Code checks that every number and every name in the text is in the fact sheet. If the check fails, the reply
   keeps the template text.

Questions, data gaps and declines always stay templated, so that the words the test script looks for always appear.

## 3. Bonus track A: rules nobody wrote down

Material: `bonus/a_planner_changes/suggestion_log.csv` (635 suggestions from Dec 2024 to Dec 2026 and what the
planners did with them). The track switched from B to A (decision log #14).

**Step 1, done: the pattern finder** (`app/mining/`, run `python -m app.mining`). It only counts, so the same log
always gives the same findings. Four general detectors:

| Detector | Habit | Rule kind |
|---|---|---|
| rounding | A supplier's order lines always end on a multiple of N | `line_multiple` |
| pause | A supplier's suggestions are always rejected around the same date, in several years | `order_limit`, 0 units |
| seasonal | A category is raised or cut by about the same share in the same months | `demand_change` |
| cap | Order lines of one scope are always cut back to the same largest quantity | `order_limit`, max units |

A habit needs at least 5 rows, at least 2 years and 90 % agreement. Every other change is listed as a one-off with
the reason. Findings on the real log:

| Finding | For / against | Effect on the 2027 plan |
|---|---|---|
| Mekoralis Trading: order only in multiples of 500 | 90 / 0 | Yes: all Mekoralis lines become multiples of 500, plan cost about +1 % |
| Wiszelka Partners: no orders in mid-February (week 7) | 9 / 0 | Hardly: week 7 alone changes nothing; the log cannot tell whether weeks 5 to 9 belong to the break, so Agnes asks. With weeks 7 and 8 the solver moves the week-8 orders to other weeks (+6 euros). |
| Drinks: orders raised by about 16 % in May to July | 30 / 0 | No (outside the plan), shown with a note |
| Castorella Alimentos: no orders in August | 5 / 0 | No (outside the plan), shown with a note |

One-offs that stay one-offs: "truck was full", "enough stock", "retailer promotion", "asked by sales", "stock count
was wrong", "product on hold" and 15 changes without a comment.

**Step 2, done: findings inside Agnes.** Three calls next to the six interface calls (the final test never
calls them):

- `GET /discoveries`: the findings with evidence, open question and status (`new`, `proposed`, `active`,
  `rejected`), plus the one-offs.
- `POST /discoveries/{id}/propose`: runs the rule entry through the normal pipeline (checks, solve, self-check) and
  returns an ordinary proposal that starts with the evidence. Body `{"weeks": [7, 8]}` settles the weeks of a
  break. A finding outside the plan is declined with the reason and stays listed.
- `POST /discoveries/{id}/reject`: marks it rejected; a pending proposal from it is dropped.

A finding becomes active only through the usual `POST /approve`; the stored rule has the source
`planner log: <id>`. `/reset` clears active findings and rejections. `PLANNER_LOG` sets the log path (`""` turns the
finder off). Tests: `tests_core/test_mining_agent.py`.

**Next (frontend):** a panel in the chat page: findings, evidence, the open question (week picker for a break),
buttons "Propose" and "Reject". The calls, real example replies and a suggested layout are in
[`TRACK_A_API.md`](TRACK_A_API.md).

## 4. Demo story and presentation

A suggested story, one step per difficulty level:

1. A plain rule ("Keep 30 days of safety stock for all drinks") → proposal → approve → plan difference and cost.
2. A combined rule with timing and an exception (ex-04 Brenkhof every second week).
3. A document: the Brenkhof email thread. The system quotes the sentence that matters.
4. A conflict: a 30-day maximum while a 45-day safety stock is active → a useful question → the planner's answer →
   proposal.
5. An honest decline: 90 days of safety stock does not fit into the warehouses. The system shows the numbers.
6. A new concept: the coconut harvest limit → buy elsewhere at a higher price.
7. Bonus track A: Agnes shows what she found in two years of planner changes, with the evidence, and the planner
   approves the Mekoralis pallet rule (visible plan change) and sees the honest Wiszelka question (the log proves
   only week 7).

Also show:

- **Extensibility:** add a new rule kind live, or show the diff of one kind file (schema, validate, compile,
  explain). This supports the 25% design criterion.
- **Coverage matrix:** checker check type and data-change type → rule kind → test case.
- **Trust:** the self-check that runs the checker on every proposed plan before the system answers.

The presentation also needs the evaluation results and the decision log (these two are part of the core work).

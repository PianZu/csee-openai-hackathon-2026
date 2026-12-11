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

## 3. Bonus track B: from an external signal to a new rule

Material: `bonus/b_external_signal/` (6 news items, 6 prepared supplier replies).

1. Read the news. Decide which items are a risk for this company's purchase plan (match products, categories,
   suppliers and countries against the data). Warn the planner and say why.
2. Draft inquiries to suppliers who could help. Show them as drafts. Never send email.
3. Read the prepared reply of each supplier instead of waiting.
4. Run each reply through the core pipeline as a document. The replies contain rules that map to existing kinds,
   for example "at most 3,000 units of coconut products until the end of March" (sum limit) and "prices rise by 6
   percent from 1 February" (price change by week). A reply without useful content gives no rule, and the system
   says so.
5. The planner approves each proposed rule.

Why B and not A: B reuses the core pipeline. Track A needs a separate pattern-mining engine over
`bonus/a_planner_changes/suggestion_log.csv`.

## 4. Demo story and presentation

A suggested story, one step per difficulty level:

1. A plain rule ("Keep 30 days of safety stock for all drinks") → proposal → approve → plan difference and cost.
2. A combined rule with timing and an exception (ex-04 Brenkhof every second week).
3. A document: the Brenkhof email thread. The system quotes the sentence that matters.
4. A conflict: a 30-day maximum while a 45-day safety stock is active → a useful question → the planner's answer →
   proposal.
5. An honest decline: 90 days of safety stock does not fit into the warehouses. The system shows the numbers.
6. A new concept: the coconut harvest limit → buy elsewhere at a higher price.
7. Bonus track B, if done.

Also show:

- **Extensibility:** add a new rule kind live, or show the diff of one kind file (schema, validate, compile,
  explain). This supports the 25% design criterion.
- **Coverage matrix:** checker check type and data-change type → rule kind → test case.
- **Trust:** the self-check that runs the checker on every proposed plan before the system answers.

The presentation also needs the evaluation results and the decision log (these two are part of the core work).

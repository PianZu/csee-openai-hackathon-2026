# Trust guarantees

This page lists what Agnes guarantees to the planner, which code enforces each guarantee, and which test checks it.
Line numbers refer to the code at the time of writing.

## 1. Nothing goes live before approval

**Guarantee.** `GET /plan` and `GET /rules` do not change until `POST /approve`. A message, a planner-log finding or a
supplier constraint creates at most one pending proposal.

**Enforcement.**

- `Agent.message` and `_handle_rules` (`app/agent.py:218`, `app/agent.py:600`) write only `self.pending`. The live
  plan (`self.orders`) and rules (`self.active`) change only in `Agent.approve` (`app/agent.py:179`).
- `GET /plan` returns `self.orders` (`app/agent.py:162`). All judge calls hold the agent lock (`app/main.py:100-143`).
- If a message fails with an exception, `POST /message` drops the pending proposal and answers with a decline
  (`app/main.py:116-119`).
- Track A and Track B call the same `_handle_rules`. Their read calls (`GET /discoveries`, assess, read) do not
  write `pending`, `active` or `orders`.

**Tests.**

- `tests/run_tests.py:208` and `tests/run_tests.py:223-249` compare `/plan` before every approval. A plan that changes
  early loses the turn's points. In the release ship test on `f6df94b`, all 33 public turns kept the plan unchanged.
- `tests_core/test_mining_agent.py::test_a_finding_is_only_a_proposal_until_approve`,
  `tests_core/test_signals_replies.py::test_one_constraint_becomes_a_proposal_and_only_approve_activates_it`,
  `tests_core/test_ui.py::test_ui_state_does_not_change_the_plan_or_rules`.

## 2. The same rules on the same data give the same plan

**Enforcement.**

- CP-SAT uses fixed workers, `random_seed = 1` and a deterministic time limit (`app/planning/model.py:36-44`,
  `app/planning/model.py:363-367`). The wall-clock limit is only a safety net. When it stops a solve, the service
  logs a warning (`app/planning/model.py:373-380`).
- Model answers are cached by a SHA-256 key of call name, model, instructions, input and schema (`app/llm.py:58`).
  The same message gives the same reading.
- Data corrections are rules applied in memory. The database file is never changed.

**Tests.** The release history test reached the same active rules through two different conversations (a direct
path, and a path with an extra add, a replace and a remove). Result on `f6df94b`: identical plans, 0 of 121 order
lines differ ([release results](../tests_core/level-4-5-results.md#ship-test)).
`tests_core/test_mining.py::test_same_log_gives_the_same_result` checks Track A.

**Limit.** On a busy machine the wall-clock limit can stop a solve before the deterministic limit. The plan then
depends on machine speed. In the final gate under heavy host load, the startup solve of the basic plan hit this
limit. Repeated runs still gave the same plans line for line, but two different histories with the same final rules
gave different valid plans ([evaluation](EVALUATION.md#2-results-per-level)).

## 3. Rules are data, not code

**Guarantee.** The model never writes or runs code. It returns rule entries in a strict JSON schema.

**Enforcement.**

- The model answer is `understand.Understanding` (`app/understand.py:29`). Every rule is a `schema.Rule` with a
  `kind` from the closed list `KindName` (`app/rules/schema.py:143`). Strict Structured Outputs reject other shapes.
- Each kind maps to a fixed compiler in `KINDS` (`app/rules/kinds.py`). The engine calls only these compilers
  (`app/rules/engine.py:102`). The `app/` package contains no `eval` or `exec`.
- Approved rules are visible as JSON at `GET /rules`.

**Tests.** `tests_core/test_golden.py` (hand-written rule JSON for all 17 example cases),
`tests_core/test_rule_registry.py` (the model contract stays the same when the compiler registry changes).

## 4. Code checks every model output

| Check | Enforcement | Test |
|---|---|---|
| A quote must appear in the source text (case and spacing ignored) | `ingest.quote_found` (`app/ingest.py:142`), used in `_check_reading` (`app/agent.py:531`). A missing quote triggers one reread. | `test_agent_core.py::test_quote_matching_ignores_case_and_spacing` |
| Every name resolves to a product, supplier, category, country or warehouse in the data | `app/rules/resolve.py`. An unknown or ambiguous name becomes a question. | `tests_core/test_golden.py` (issue codes such as `ambiguous_scope`), `tests_core/test_kinds.py` |
| A second model call compares the resolved rule with the planner's words | `app/verify.py`; `_check_reading` (`app/agent.py:518`). A mismatch triggers one reread; a remaining mismatch becomes a question, but never while the planner answers a question. | `test_agent_core.py::test_verify_*`; probe: 22/22 correct readings pass, 75/75 one-field changes flagged (`scripts/probe_verify.py`) |
| A data gap is reported only when a rule needs the data | Read-only audit `app/data_audit.py`; issues per rule scope in `_issues_reply` (`app/agent.py:741`) | `test_agent_core.py::test_a_data_gap_*` |
| Questions come only from provable triggers: unknown or ambiguous names, overlapping scopes, a needed data gap, a conflict with a named active rule, or the model's explicit "too vague" | `_issues_reply`, `_precheck` (`app/agent.py:797`), `_diagnose` (`app/agent.py:1041`) | `test_agent_core.py::test_precheck_*`; 26/26 reworded rules gave the same outcome |
| A rule that no plan can obey is declined with the numbers | `_precheck` (capacity, floor above ceiling, warehouse floor), `_diagnose` (infeasible even alone) | `test_agent_core.py::test_precheck_declines_*` |
| Every offered plan passes the starter checker and the engine's own checks | `Program.check_plan` (`app/rules/engine.py:45`) | `test_kinds.py::test_a_warehouse_floor_is_planned_and_verified_outside_the_checker` |

## 5. A stale browser tab cannot approve the wrong proposal

`POST /ui/approve` and `POST /ui/discard` carry the `run_id` of the proposal that the page shows. If the pending
proposal is a different one, the service answers HTTP 409 and changes nothing (`current`, `app/main.py:219-238`).
The judge call `POST /approve` is unchanged.
Tests: `tests_core/test_ui.py::test_a_stale_run_id_changes_nothing`, `test_the_current_run_id_approves`,
`test_the_judge_approve_with_an_empty_body_still_works`. Browser check: 7 / 7 stale-tab steps on `f6df94b`.

## 6. Track A: findings show their evidence

- The finder only counts (`app/mining/discover.py`). The same log always gives the same findings.
- Each finding carries `Evidence` (`app/mining/discover.py:45`): rows for and against, share, years, row IDs and
  planner comments. Since `3834903`, `first_seen`, `last_seen` and a `stopped`
  flag show whether the habit is still current.
- A habit needs at least 5 rows, at least 2 years and 90 % agreement (`Thresholds`, `app/mining/discover.py:34`).
  Everything else is listed as a one-off with a reason.
- A finding is never active by itself. It becomes a pending proposal and goes live only through `POST /approve`.
- Tests: `tests_core/test_mining.py` (including a made-up log), `tests_core/test_mining_agent.py`.

## 7. Track B: outside signals are isolated

Track B is a backend-only extension (no UI). The judge never calls `/signals`.

- Reading news and replies changes nothing: no rule, no plan, no pending proposal. Drafts are never sent; there is
  no send call.
- If the model call fails, assess and read answer with a question and change nothing (`app/agent.py:400-406`,
  `app/agent.py:458-466`).
- Each constraint is its own proposal through `_handle_rules`, with the source prefix `supplier reply: `.
- A supplier can set rules only for itself and only kinds with `supplier_allowed=True` (`_own_rule`,
  `app/signals/replies.py:129`). A constraint whose quote is not in the reply becomes an unclear statement, not a
  proposal (`app/signals/replies.py:162-164`).
- Code corrects the news judgement: unknown names are dropped, and an effect after the last order week is only
  `watch` (`app/signals/assess.py:231-261`).
- Tests: `tests_core/test_signals.py`, `tests_core/test_signals_replies.py`, `tests_core/test_signals_api.py`,
  `tests_core/test_signals_isolation.py`.
- Trade-off: Track B model calls hold the agent lock (`app/main.py:244-303`), so a judge call waits while an assess
  or read runs. The judge does not call `/signals`, so this does not affect the final test.

## Examples of Agnes replies

The texts below are copied verbatim from the release reports. Each turn scored 1.0.

**A question (conflict with an active rule).** Public case ex-12, turn 2, ship test on `f6df94b`. Planner: "Never
hold more than 30 days of stock of any product."

> The new rule conflicts with the active rule(s) R1: Keep at least 45 days of forecast demand in stock for each snack product at the end of every week. (min_stock; days 45, at end); R2: In each week when an order arrives, stock for each product must not exceed 30 days of forecast demand. (max_stock_on_arrival; days 30). For Coconut Chips 100 g in Hamburg, the minimum stock (2,662 units) is above the maximum stock when an order arrives (1,774 units), so no order can arrive and the minimum cannot be kept. Which rule should apply to these products?

**A decline (impossible rule).** Blind confirmation case c-04, turn 1, on `fd0b6c5`. Planner: "For March, the
Hamburg site has to keep at least 95,000 units on hand in total at the end of each week."

> I cannot apply this rule: it asks for at least 95,000 units in Hamburg at the end of week 9, but the warehouse capacity is 86,000 units. No plan can obey it, so I decline it; no rule was changed.

**A data-gap report.** Public case ex-11, turn 1, ship test on `f6df94b`. Planner: "Keep 45 days of safety stock for
products from Thailand, and 20 days for all others."

> The rule depends on data that is missing or wrong: Supplier Mekoralis Trading has no country in the data, so I cannot tell whether Coconut Chips 100 g, Rice Crackers 150 g, Cashew Mix 200 g, Banana Chips 120 g, Iced Green Tea 500 ml, Jasmine Rice 1 kg, Cleaning Sponges 5-pack, Waste Bags 30-pack count as products from Thailand. These products have suppliers in Thailand and also in other countries: Coconut Water 500 ml, Coconut Milk 400 ml, Shampoo 300 ml. Should such a product count when at least one of its suppliers is there, or only when all are?

**Unchanged before approval.** Public case ex-01, turn 1, ship test on `f6df94b`. Planner: "Keep 30 days of safety
stock for all drinks." Agnes:

> I understood the following. Approve to activate it.
> New rule R1: Keep at least 30 days of forecast demand in stock for each drink at the end of every week. (min_stock; days 30, at end)
> Total cost: 265,875 euros -> 272,520 euros (+6,646 euros).

`run_tests.py` then read `/plan`, found it equal to the plan before the message, approved, and recorded the outcome
`plan correct`. A plan that changed early would have the suffix "; the plan changed before the approval"
(`tests/run_tests.py:247-249`). None of the 33 public turns and none of the 8 blind confirmation turns has it.

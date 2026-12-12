# Potential Bugs & Improvements

Audit of `origin/main` (`316d3f8`) against the Spherecast challenge rubric (`docs/spherecast/challenge.pdf`) and final-test interface (`INTERFACE.md`).

> Note: Two earlier gaps—correcting `Product.ShelfLifeDays = 0` via `data_fact` (`1e71df8`) and warehouse-wide aggregate stock floors (`warehouse_stock_min`, `a065f86`)—are already implemented on `origin/main`.

---

## High Impact (Unseen Rules & Hard Time Limits)

### 1. `exclude_supplied_from_countries` hardcodes `country_match="any"`
- **Where:** `app/rules/resolve.py` (lines 167–170), `app/agent.py` (lines 625–627)
- **What happens:** `exclude_supplied_from_countries` always calls `_from_countries(..., "any")`. If a planner resolves a mixed-country ambiguity with `"all"` (e.g., *"45 days only when ALL suppliers are in Thailand; 20 days for all others"*), the first rule selects `country_match="all"` while the fallback rule (`all=True, exclude_supplied_from_countries=["Thailand"]`) still excludes `"any"`. Mixed-country products are excluded from **both** rules, producing a wrong plan (`-0.5`).
- **Fix:** Pass `selector.country_match or "any"` in `resolve.py`, and propagate the answered `country_match` to `exclude_supplied_from_countries` in `agent.py`.

### 2. `_diagnose()` can exceed the 5-minute per-call timeout
- **Where:** `app/agent.py` (lines 30, 1041–1060)
- **What happens:** `DIAGNOSE_BUDGET_SECONDS = 150.0` is measured from the start of `_diagnose()`, not from `self._message_started`. If the main solve already spent ~150 s (`solver_max_seconds`) before returning `UNKNOWN`/`INFEASIBLE` on a late turn, `_diagnose()` can burn another 150 s (>300 s total). Exceeding 5 minutes scores `0` for the turn **and `0` for every remaining turn of the case**.
- **Fix:** Bound both `_diagnose()`'s loop and its inner solve `max_seconds` by `max(0.0, CALL_BUDGET_SECONDS - (time.perf_counter() - self._message_started))`.

### 3. `verify.py` compiles each entry in isolation (missing active rules & sibling facts)
- **Where:** `app/verify.py` (lines 113–131)
- **What happens:** `render_entry()` calls `engine.compile_rules(data, [("entry", rule)], findings)` on each proposed rule alone against raw `data`, ignoring active rules and sibling `data_fact` / `lane_add` / `price_change` entries from the same message. When a constraint depends on an active or same-turn country correction, shelf-life fix, or newly added lane, `render_entry()` prints `(code could not resolve it: ...)` to the verifier LLM, risking false mismatch flags, unnecessary retries, or a needless question (`0` points).
- **Fix:** Compile the full candidate rule list (`kept + added`) once in `verify.build_input()` and render each new entry from its compiled scope in that `Program`.

### 4. `compile_lost_sales_max` silently defaults `percent_of` to `0`
- **Where:** `app/rules/kinds.py` (lines 425–444)
- **What happens:** `value = rule.params.value if rule.params.value is not None else (rule.params.units or 0)`. If an unseen rule expresses a percentage limit (e.g., *"at most 5% lost sales"* or *"at least 95% service level"*) and the model sets `percent_of`, `compile_lost_sales_max` ignores `percent_of` and silently compiles `value = 0` (zero lost sales allowed), causing either a wrong plan or false infeasibility.
- **Fix:** Explicitly support `percent_of` (floored share of total demand in scope) or raise `RuleValueError` when neither `value` nor `units` is provided.

### 5. `largest_order` upper bound depends only on demand
- **Where:** `app/planning/model.py` (lines 23, 114–125)
- **What happens:** `base_largest = math.ceil(average * ORDER_HORIZON_WEEKS) + lane["min_order_quantity"]`. For a low-demand product (or a warehouse with 0 demand for a SKU), a large fixed-unit `min_stock` or `order_size_min` rule can require an order larger than `base_largest`, making a feasible rule falsely `INFEASIBLE`.
- **Fix:** Raise `largest_order` to also cover any explicit unit floor (`end_stock_min`, `start_stock_min`, `order_size_min`) targeting that product/warehouse, bounded by warehouse capacity.

---

## Medium Impact (Runtime Margin, Polish & Consistency)

### 6. Non-binding rules still trigger a full CP-SAT solve
- **Where:** `app/rules/engine.py` (lines 153–195)
- **What happens:** Even when `basic_orders` (the already-solved unconstrained basic plan) obeys every active rule and there are no `data_changes` or `extra_costs`, `engine.solve()` still runs a full 40-deterministic-second CP-SAT solve (plus potential refine).
- **Fix:** Short-circuit when `hint` (`basic_orders`) is feasible and `not program.data_changes and not any(c.extra_costs for c in program.compiled.values())` to save ~40–60 s per non-binding turn against the 120-minute final-test cap.

### 7. `approved_turn` is always `0` in `GET /rules`
- **Where:** `app/agent.py` (lines 172, 179–200, 634)
- **What happens:** Stored rules are created with `approved_turn=0` and `approve()` never tracks or updates the turn number, so `GET /rules` (inspected directly by the jury) reports `"approved_turn": 0` for every active rule.
- **Fix:** Maintain an approval counter on `Agent` (reset in `reset()`) and stamp `approved_turn` on newly added rules inside `approve()`.

### 8. Bonus Track B is not wired into the Web UI

Addressed on `feat/track-b-ui`: the header button "News and replies" opens a panel with the news assessments, inquiry drafts, supplier replies and their constraints. Propose and Reject call the `/signals` endpoints; the proposal appears in the chat with the usual Approve.
- **Where:** `app/web/app.js`, `app/main.py` (lines 214–274)
- **What happens:** Track B endpoints (`/signals/news`, `/signals/news/{id}/assess`, `/signals/replies`, `/signals/replies/{id}/read`, `/signals/candidates/{id}/propose|reject`) are implemented and tested on the backend, but `app/web/app.js` only integrates Track A (`/discoveries`).
- **Fix:** Add a lightweight Signals panel/tab in `app/web/` if Track B will be shown in the live UI demo.

### 9. Stale / duplicate documentation on `main`

Addressed in the documentation refresh. [DECISIONS.md](docs/DECISIONS.md) is the one-page submission log, and [RULES.md](docs/RULES.md) and [DESIGN.md](docs/DESIGN.md) describe the production service.

- **Where:** `docs/RULES.md`, `docs/DECISIONS.md` vs `docs/DECISION_LOG.md`, `docs/DESIGN.md`
- **What happens:**
  - `docs/RULES.md` still documents the legacy LangGraph `rules/` package (`stock_bound`, `line_limit`, `total_limit`) instead of the production `app/rules/` (`min_stock`, `order_limit`, `sum_limit`).
  - Both `docs/DECISIONS.md` (which still says `"No chat UI yet"`) and `docs/DECISION_LOG.md` exist in `docs/`.
- **Fix:** Consolidate to one up-to-date decision log and update or clearly mark `docs/RULES.md` as legacy so judges reviewing the repository aren't misled.

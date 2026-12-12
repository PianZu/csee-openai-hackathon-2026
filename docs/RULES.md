# Agnes rule format

Agnes stores each approved rule as data. A rule has a `kind`, selectors for products, suppliers and warehouses, a time window, parameters and an optional exception. The compiler resolves names against the current dataset and produces constraints or data changes. The same format is used for chat, planner-log findings and supplier constraints.

For example, “Order from Brenkhof only every second week starting in week 1, except when stock falls below 10 days” produces an entry like this:

```json
{
  "kind": "order_limit",
  "description": "Order from Brenkhof every second week, with an exception for low stock.",
  "suppliers": {"names": ["Brenkhof Produktion"]},
  "weeks": {"every_n_weeks": 2, "from_week": 1, "mode": "except"},
  "params": {"max_units": 0},
  "unless": {"stock_days_below": 10}
}
```

The rule blocks orders in weeks outside the rhythm. If start stock for a line drops below the threshold, the block lifts for that line. `GET /rules` wraps each approved entry under `rule`, with its rule ID, description, source quote and approval turn. The resolver uses IDs internally. See the [rule schema](../app/rules/schema.py) and [fixed interface](../INTERFACE.md).

## Shared fields

| Field | Examples and behavior |
|---|---|
| `products` | Names, categories, text in names, or suppliers and countries that supply the product. Product lists can be combined and exclusions applied. `country_match` can distinguish products with any matching supplier from those with all suppliers matching. |
| `suppliers` | Supplier names, countries and excluded names. The rule kind determines how supplier selection is applied. |
| `warehouses` | Warehouse names. An empty list means all warehouses. |
| `weeks` | Explicit weeks, bounds by week or ISO date, or a rhythm from a starting week. `mode: "except"` selects the complement. |
| `params` | Kind-specific values, such as `days`, `units`, `value`, or `percent_of`. |
| `unless` | Low-stock exceptions for order limits, in days of demand or units. |

An addition can contain several entries, for example one stock target per warehouse. A replacement or removal names the active rule IDs and takes effect only after approval.

## Supported rule kinds

| Kinds | What they express |
|---|---|
| `min_stock`, `max_stock_on_arrival` | Per-product stock floors and arrival ceilings, using units, days of demand or a share of shelf life. |
| `warehouse_stock_min` | A floor on total end stock in a warehouse for all or selected products, by week. Agnes checks this aggregate itself because it is outside the starter checker's rule vocabulary. |
| `order_limit`, `order_size_min`, `line_multiple` | Line limits and closures, minimum order sizes, and pallet or pack multiples. |
| `sum_limit` | Aggregate quantity, spend or order counts, with optional grouping and a penalty for exceeding a soft cap. |
| `lost_sales_max`, `stock_value_max`, `total_cost_max`, `extra_cost` | Limits on lost sales, inventory value or total cost, and charges per order, line or unit. |
| `lane_add`, `price_change`, `lead_time_change`, `moq_change`, `demand_change`, `capacity_change` | Supply lanes and changes to planning inputs. Some values can vary by order week or planning week. |
| `data_fact` | Correct a supplier country or a product shelf life before compiling rules that depend on it. |

For complete field definitions see [the schema](../app/rules/schema.py). The [golden fixtures](../tests_core/golden_rules.py) show how the examples use these parts.

## Extending the compiler

1. Implement a compiler using the shared resolver and the existing checker constraints, data changes or cost terms.
2. Register it in [the compiler registry](../app/rules/kinds.py) with its compilation phase and supplier-reply eligibility. The engine applies facts first, then data changes in rule order, then constraints.
3. For a new kind the model should emit, extend the public schema and model rule guide deliberately and verify the resulting contract. An internal compiler registration alone does not expand the model's vocabulary. Add solver and validation support when the new kind needs a planning primitive the current model cannot express.

Run `python -m pytest tests_core/test_rule_registry.py tests_core/test_golden.py tests_core/test_kinds.py` for the contract, compiler and solver regressions. The contract test compares the model payloads with the recorded baseline while an extra internal kind is registered.

### Worked example: `warehouse_stock_min`

Commit `a065f86` added a floor on the total end stock of a warehouse. The starter checker has no check type for
this aggregate, so the engine checks it itself. The commit changed eight files. The steps below use the current
file locations. (In `a065f86` the model guide text was still in `app/rules/kinds.py`; commit `316d3f8` moved it to
`KIND_GUIDE` in `app/understand.py`.)

1. **Schema.** Add `"warehouse_stock_min"` to `KindName` in `app/rules/schema.py:143`. The model can now emit the kind.
2. **Compiler.** Write `compile_warehouse_stock_min` in `app/rules/kinds.py:186`. It reuses the shared helpers
   for products, warehouses and weeks, requires `params.units`, and emits one check of the new type
   `warehouse_end_stock_min` (`WAREHOUSE_STOCK_MIN`, `app/rules/kinds.py:18`). The type is listed in
   `OWN_CHECK_TYPES`, so the engine keeps it away from the starter checker.
3. **Registry and phase.** Register `Kind("warehouse_stock_min", compile_warehouse_stock_min)` in `KINDS`
   (`app/rules/kinds.py:699`). The default phase is `CompilationPhase.CONSTRAINT` and `supplier_allowed` is
   `False`, so a supplier reply cannot set this rule.
4. **Model guide.** Add one entry to `KIND_GUIDE` in `app/understand.py:158`: what the rule means, when to use
   `min_stock` instead, and the parameter (`units`).
5. **Solver.** Add `_check_warehouse_end_stock_min` in `app/planning/model.py:315`. It adds one CP-SAT constraint
   per warehouse and week: the sum of end stock is at least `units`.
6. **Engine check.** `Program.check_plan` (`app/rules/engine.py:45`) runs the starter checker first and then
   `_own_violations` (`app/rules/engine.py:71`) on the checker's own stock simulation. A plan that breaks the floor
   is never offered.
7. **Decline before a solve.** `_warehouse_floor_conflict` (`app/agent.py:929`, called from `_precheck`) declines a
   floor above warehouse capacity, or a floor before the first possible arrival that the start stock cannot reach.
8. **UI label.** One entry in `TYPE_NAMES` in `app/web/app.js`.
9. **Tests.** `tests_core/test_kinds.py`: the floor is planned by the solver and verified outside the checker.
   `tests_core/test_agent_core.py`: the two decline cases of step 7.

No change to the selectors, the week logic, the verify step or the approval flow was necessary.

## Adding a rule source

Chat, Track A (planner log) and Track B (supplier replies) all feed the same pipeline. A new source follows the same
pattern:

1. The source produces rule entries (`schema.Rule`) and checks them in code. Track A counts rows in the log
   (`app/mining/discover.py`). Track B drops unknown names, rejects quotes that are not in the reply, and keeps only
   rules that the replying supplier may set (`_own_rule` in `app/signals/replies.py:129`).
2. The agent wraps the entries in an `understand.Understanding` and calls `_handle_rules` (`app/agent.py:600`)
   with a `source` prefix: `LOG_SOURCE = "planner log: "` or `REPLY_SOURCE = "supplier reply: "`
   (`app/agent.py:32`). From here the entries pass the same name resolution, data-gap checks, prechecks, solve and
   plan check as a chat message.
3. The result is a normal pending proposal, a question, a data gap or a decline. It replaces an open proposal, like a
   new chat message.
4. Only `POST /approve` makes the rule active. The stored rule keeps `source`, for example
   `planner log: rounding-mekoralis-trading-500`.
5. The source derives the status of each item from the agent state and the prefix (`_finding_status`,
   `app/agent.py:285`; `_candidate_status`, `app/agent.py:420`): `new`, `proposed` (in the pending proposal),
   `active` (in the active rules) or `rejected` (marked by the planner; `/reset` clears the mark).

## Adding a Track A detector

The detectors are functions in `app/mining/discover.py`: `find_rounding`, `find_pauses`, `find_seasonal` and
`find_caps`. Each detector receives the log rows, the dataset, a `PlanCalendar` and the `Thresholds`, and returns
`Discovery` objects. To add one:

1. Write `find_<pattern>(rows, data, cal, limits) -> list[Discovery]`. Group the rows by scope, split them into
   rows that follow the pattern and rows that do not, and build the `Evidence` with `_evidence` (support and against
   counts, share, years, row IDs, planner comments).
2. Accept a habit only when `_passes` is true. With the default `Thresholds` this needs at least 5 supporting rows,
   rows from at least 2 years and a share of at least 90 %. All other changed rows become one-offs with a reason.
3. Express the habit as an existing rule kind in `Discovery.rule`. Set `affects_plan` and `plan_weeks`, and set
   `question` when the log cannot settle a value (for example how long a break lasts).
4. Add the detector to `discover()` and add its name to the `pattern` literal of `Discovery`.
5. Test it in `tests_core/test_mining.py` with the real log and with a made-up log
   (`test_made_up_log_finds_its_own_habits`). The made-up log shows that the detector is not tuned to the real log.

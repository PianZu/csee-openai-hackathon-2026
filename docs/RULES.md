# Rules as data: the general parts

Every business rule is stored as one JSON entry built from the same few parts. Code written once (`rules/`) applies any combination of them, so the model never writes code for a rule, and a new kind of rule usually needs no new code at all.

```json
{
  "id": "R6",
  "type": "line_limit",
  "description": "Order from Castorella Alimentos only in weeks 1, 3, 5, 7, 9 and 11, except for products with less than 5 days of stock",
  "scope": {"products": null, "suppliers": [6], "warehouses": null, "weeks": [2, 4, 6, 8, 10, 12, 13]},
  "intent": {"suppliers": {"ids": [6]}, "weeks": {"weeks": [1, 3, 5, 7, 9, 11], "complement": true}},
  "params": {"max_units": 0, "unless_below": {"unit": "days", "value": 5}},
  "source": "message",
  "source_text": "Order from Castorella Alimentos only in weeks 1, 3, 5, 7, 9 and 11, ..."
}
```

- **`scope`**: resolved ids, with `null` meaning "all". Plans come only from these ids, so the same rules always give the same plan.
- **`intent`**: the scope as the planner said it (category, exclusion, supplier country, week pattern). It keeps `/rules` readable and shows how the ids were derived.
- **`params`**: what the rule type needs, listed below.

## Parts

### Scope selectors (`rules/scope.py`)

| Selector | Fields | Example |
|---|---|---|
| Products | `ids`, `categories`, `name_contains` add products; `supplier_ids`, `supplier_countries` + `country_match` (`any` / `all` / `none`) keep products by their suppliers; `exclude_ids`, `exclude_categories` remove products | "drinks", "coconut products", "products from Thailand", "all except Personal Care" |
| Suppliers | `ids`, `countries` | "Lotavana Foods" |
| Warehouses | ids | "in Hamburg" |
| Weeks | `weeks` or `from_week`..`to_week`, then `every` + `start_week`, `except_weeks`, `complement` | "weeks 4 to 6", "from week 8 on", "only every second week from week 1" |

When the data cannot answer a scope, the resolver asks instead of guessing. Examples: a supplier without a country (data gap), a country written as a code such as `TH` (question), or products with suppliers both inside and outside a country (question).

### Rule types (`rules/registry.py`)

| Type | Params | Meaning |
|---|---|---|
| `stock_bound` | `position` end / start / start_on_arrival, `bound` min / max, `unit` units / days, `value` | Stock of each product, warehouse and week, from the first week a new order can arrive. Days use the forecast (S × 91 ≥ days × 13-week forecast); minimums round up, maximums round down. |
| `line_limit` | `max_units` (0 blocks), `multiple`, `min_units`, `unless_below` {unit, value} | Each order line (supplier, product, warehouse, order week). `unless_below` lifts the maximum when the stock at the start of the order week is lower. |
| `total_limit` | `measure` quantity / spend / orders, `op` ≤ / ≥, `value`, `penalty_per_unit` | A total over all order lines in scope. With a penalty the limit is soft. `value` 0 plus a penalty is an extra cost such as a surcharge. |
| `order_minimum` | `min_units` | Each order (supplier, warehouse, week) has at least this many units of the products in scope. |
| `stock_value_limit` | `max_value` | End-of-week stock value per warehouse, valued at the lowest price. |
| `lost_sales_limit` | `max_units` or `max_share_percent` | Lost sales over the scope. |
| `data_change` | `field` capacity / price / lead_time / min_order_quantity / demand / supplier_country / new_lane, `mode` set / percent_of / change_percent / add, `value` / `text` | Changes the data before planning. All rules then use the new value, also for some weeks only. |

Changes to the rule set are `add`, `replace` (with target ids) and `remove`. A rule is replaced or removed only when the planner says so.

## How the examples map onto the parts

| Example | Parts |
|---|---|
| ex-01, 09, 13: safety stock for a group | `stock_bound` min days, products by category |
| ex-03, 17; ex-16 R9: minimum units | `stock_bound` min units, products by id, warehouse |
| ex-05: different values per warehouse, then from week 8 | one `stock_bound` per warehouse; weeks `from_week` 8 |
| ex-11: products from Thailand, 20 days for all others | `stock_bound` with `supplier_countries` + `country_match` any / none, after `data_change` supplier_country fixes |
| ex-12; ex-16 R7: maximum when an order arrives | `stock_bound` max days, position start_on_arrival, `exclude_categories` |
| ex-02, 07, 08; ex-16 R2: closures | `line_limit` max 0 for a supplier in some weeks (dates → weeks with the `weeks_for_dates` tool) |
| ex-04; ex-16 R6: order rhythm with a low-stock exception | `line_limit` max 0, weeks `every` / list with `complement`, `unless_below` days |
| ex-10; ex-16 R3: pallets and packs | `line_limit` multiple |
| ex-06; ex-16 R4: budget with an exclusion | `total_limit` spend ≤, weeks, `exclude_categories` |
| ex-14; ex-16 R8: supplier capacity for a product group | `total_limit` quantity ≤, supplier, `name_contains` or category |
| ex-15: capacity during a renovation | `data_change` capacity percent_of 40, warehouse, weeks |

Checker types that the examples do not use are covered as well:
- `start_stock_min` → `stock_bound` start min
- `lost_sales_max` → `lost_sales_limit`
- `order_size_min` → `order_minimum`
- `stock_value_max` → `stock_value_limit`
- `sum` of orders, `sum ≥` and `sum` with a penalty → `total_limit`
- `cost_max` (a rule that only adds a cost) → `total_limit` with value 0 and a penalty
- data changes of price, lead time, minimum order, demand and new lanes → `data_change`

## Before a rule is proposed

1. **Scope and data** (`rules/scope.py`, `rules/compile.py`, `rules/data_quality.py`). Missing or wrong values are found by general checks: a missing country, a country code, a missing lead time, a price far from its category, a shelf life of 0. A rule stops with a `data_gap` only when it needs one of these values for a supplier or product the planner named. Otherwise the proposal mentions the issue.
2. **Fast checks with numbers** (`rules/feasibility.py`): a minimum above a maximum on the same stock (a conflict, so a question naming the active rule), or minimums above the warehouse capacity (an impossible rule, so a decline).
3. **A solve at proposal time** (`rules/engine.py`), warm-started from the current plan. Only a rule set with a plan becomes a proposal. Without one, if the new rule works on its own, the answer is a question about the conflict; otherwise it is a decline. `/approve` then makes the stored plan live without solving again.

## Tests

- `python evals/golden_rules.py`: the expected rules of all examples, written by hand in this format, solved and checked with the cases' own checks. It runs without the model, so it tests the rule engine on its own.
- `python evals/run_example_cases.py`: the full system through the interface, as a Langfuse experiment.

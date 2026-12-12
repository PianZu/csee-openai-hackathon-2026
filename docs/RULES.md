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

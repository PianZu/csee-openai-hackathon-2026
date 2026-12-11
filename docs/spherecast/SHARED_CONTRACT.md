# Shared planning contract v1

This internal contract lets the service, interpreter, and solver be built independently. The [final-test interface](../../INTERFACE.md) governs public HTTP requests and responses. The first integration target is [ex-01](../../examples/cases/ex-01.json).

## Interpreter → service

The interpreter receives the planner's text, attachment text with filenames, the current conversation including unanswered clarifications, approved rules, and read-only access to current planning data. It returns a JSON-compatible object with `type` and planner-facing `text`, using the four outcome types in the public interface. A `proposal` also carries an internal `change` object:

- `{"op":"add","rule":{...}}`
- `{"op":"replace","rule_id":"R1","rule":{...}}`
- `{"op":"remove","rule_id":"R1"}`

The service assigns IDs for additions and preserves the targeted ID on replacement. A rule contains a `constraints` array and may contain an `overrides` array. At least one of these arrays must contain an entry. Each constraint has a `kind`, a `scope` of resolved database IDs and optional `weeks` (1–13), and kind-specific `parameters`. One approval governs the entire array. An omitted week scope means the full horizon. Arrays are nonempty, deduplicated, and sorted. Reject unknown kinds, invalid parameters, and unresolved IDs before solving. Register each additional rule kind with its required fields and solver semantics. Keep executable logic in the application.

### Semantic rules and compilation

Keep a typed semantic rule alongside each approved set of resolved constraints. Store the source message, any clarification, and the filename and relevant passage or row for attachment-derived rules. The semantic form preserves selectors, quantifiers, fallbacks, and scoped targets. For example, `ex-11` distinguishes “at least one supplier in Thailand” from “all suppliers in Thailand” and assigns a separate target to the remaining products.

Compile the semantic form deterministically against the candidate data after applying any proposed corrections. Validate selectors, units, and weeks. Return a specific question for unresolved meaning or a data gap for a required missing value. Store the semantic form, resolved constraints, effective data or the inputs needed to reconstruct it, and verified plan together on approval. The proposal summarizes the resolved scope and material plan changes for planner review.

### SQLite resolution

- Resolve country selectors through `Product.Id → Supplier_Product.ProductId` and `Supplier_Product.SupplierId → Supplier.Id`. Deduplicate product IDs. A missing `Supplier.Country` is a data gap when it prevents deciding whether a product matches. Apply a proposed country correction before resolving the candidate product sets.
- Aggregate forecasts by product and warehouse using `Forecast.RetailerId → Retailer.Id` and `Retailer.WarehouseId`. Use horizon demand from `Settings.PlanningWeeks` and seven days per week for days-of-stock calculations. The bundled horizon is 91 days.
- Read lead time from `Supplier_Product.LeadTimeWeeks` for the exact supplier–product pair. Exclude pairs with missing lead times from baseline order eligibility as the starter planner does. When a rule requires a missing lead time, return a data gap naming the supplier and product.

### Shared fixture

The planner says “Keep 30 days of safety stock for all drinks.” The interpreter returns:

```json
{
  "type": "proposal",
  "text": "Keep at least 30 days of safety stock for each drink in both warehouses. Approve to apply.",
  "change": {
    "op": "add",
    "rule": {
      "constraints": [{
        "kind": "safety_stock",
        "scope": {
          "product_ids": [7, 8, 9, 10, 11, 12],
          "warehouse_ids": [1, 2]
        },
        "parameters": {"days": 30}
      }]
    }
  }
}
```

For `safety_stock`, `days` is a positive integer. For each scoped product and warehouse, require end-of-week stock of at least `ceil(days × sum of warehouse forecasts over the horizon / 91)`, starting in the earliest week a new order for the product can arrive and continuing through week 13. For product 7 in warehouse 1, the fixture requires 1,521 units in weeks 4–13. The interpreter resolves IDs from the catalog at runtime.

For `minimum_stock`, the semantic scope names a catalog product and optionally a warehouse. The resolved scope contains `product_ids` and `warehouse_ids`, and `parameters.units` is a positive integer. Apply the unit floor to end-of-week stock from the first week a new order for the product can arrive, using the same eligibility timing as safety stock.

## Reusable constraints and data updates

| Operation | Semantics |
|---|---|
| Stock bounds | Minimum at end of week in units or days. Maximum at start of week after deliveries when a new order arrives, in units or days. |
| Order restrictions | Block scoped order lines in selected placement weeks, optionally allowing lines when stock after deliveries is below a days-of-stock threshold. |
| Order multiples | Each scoped order line quantity is a multiple of the specified positive integer. |
| Aggregate caps | Cap total units (`measure: "quantity"`) or purchase spend (`measure: "spend"`) across scoped new order lines using `parameters.limit`. Preserve any planner-defined product group and the selected catalog names for review. Resolve exclusions before solving. Spend uses the effective unit price for the placement week. |

A proposal can also carry `corrections`, an array of session data changes such as `{"kind":"supplier_country","supplier_id":3,"country":"Vietnam"}`. Resolve the rule against the corrected candidate data and commit corrections only on approval. Corrections survive removal of the rule and are cleared on reset.

Use a rule's optional `overrides` array for temporary planning inputs, such as `{"kind":"warehouse_capacity","warehouse_id":1,"weeks":[7,8,9,10],"capacity_units":34400}`. Rebuild effective data from the original snapshot, approved corrections, and candidate overrides on every proposal. Conflicting overrides for the same field, entity, and week require clarification. Removing or replacing a rule removes its previous overrides. A warehouse capacity percentage is compiled against its normal catalog capacity and rounded down to whole units. The solver uses the resolved capacity only for the named weeks.

## Service → solver

The solver receives the planning data snapshot, the **complete** candidate rule list with service-assigned IDs, and a solve time budget in seconds. It returns one of these outcomes:

| Status | Payload and meaning |
|---|---|
| `feasible` | `orders` in public plan format and `cost_eur`. The plan satisfies the basic constraints and all candidate rules. A valid incumbent is acceptable when the budget expires. |
| `infeasible` | `reason`. The solver proved that the candidate rule set has no valid plan. |
| `timeout` | `reason`. The budget expired without a feasible incumbent or proof of infeasibility. |
| `error` | `reason`. The solver could not evaluate the request. |

The solver does not modify the input data or conversation. The service budgets time for interpretation, solving, and response serialization within the public deadline.

## Service lifecycle and integration check

1. Apply an interpreted change to a copy of approved state and solve the full candidate set before returning a proposal. Store the candidate rules, corrections, effective data, and feasible plan together as pending. Expose only `type` and `text` in the public message response.
2. If a candidate is proven infeasible with prior rules, check whether the proposed rule is feasible on its own when diagnosing a conflict. Ask about a confirmed conflict and name the active rule or rules involved. Decline a rule proved impossible on its own. Report a timeout or error as a decline with the actual reason. Only feasible candidates become pending proposals.
3. A new message supersedes the previous pending proposal. Approval commits the pending rules, corrections, effective data, and plan together and clears the pending proposal. Reset clears pending state, approved state, and conversation history and restores the baseline.
4. Run `ex-01` through the public API. Confirm the plan and active rules remain unchanged before approval. After approval, verify the full plan against the bundled checker and the case's stock checks. Reset and confirm the baseline is restored.

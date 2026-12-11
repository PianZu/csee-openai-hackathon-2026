# Shared planning contract v1

This internal contract lets the service, interpreter, and solver be built independently. The [final-test interface](../../INTERFACE.md) governs public HTTP requests and responses. The first integration target is [ex-01](../../examples/cases/ex-01.json).

## Interpreter → service

The interpreter receives the planner's text, attachment text with filenames, the current conversation including unanswered clarifications, approved rules, and read-only access to current planning data. It returns a JSON-compatible object with `type` and planner-facing `text`, using the four outcome types in the public interface. A `proposal` also carries an internal `change` object:

- `{"op":"add","rule":{...}}`
- `{"op":"replace","rule_id":"R1","rule":{...}}`
- `{"op":"remove","rule_id":"R1"}`

The service assigns IDs for additions and preserves the targeted ID on replacement. A rule contains a `kind`, a `scope` of resolved database IDs, and kind-specific `parameters`. Arrays are nonempty, deduplicated, and sorted. Reject unknown kinds, invalid parameters, and unresolved IDs before solving. Register each additional rule kind with its required fields and solver semantics. Keep executable logic in the application.

### Shared fixture

The planner says “Keep 30 days of safety stock for all drinks.” The interpreter returns:

```json
{
  "type": "proposal",
  "text": "Keep at least 30 days of safety stock for each drink in both warehouses. Approve to apply.",
  "change": {
    "op": "add",
    "rule": {
      "kind": "safety_stock",
      "scope": {
        "product_ids": [7, 8, 9, 10, 11, 12],
        "warehouse_ids": [1, 2]
      },
      "parameters": {"days": 30}
    }
  }
}
```

For `safety_stock`, `days` is a positive integer. For each scoped product and warehouse, require end-of-week stock of at least `ceil(days × sum of warehouse forecasts over the horizon / 91)`, starting in the earliest week a new order for the product can arrive and continuing through week 13. For product 7 in warehouse 1, the fixture requires 1,521 units in weeks 4–13. The interpreter resolves IDs from the catalog at runtime.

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

1. Apply an interpreted change to a copy of approved state and solve the full candidate set before returning a proposal. Store the candidate rules and feasible plan together as pending. Expose only `type` and `text` in the public message response.
2. If a candidate is proven infeasible with prior rules, check whether the proposed rule is feasible on its own when diagnosing a conflict. Ask about a confirmed conflict and name the active rule or rules involved. Decline a rule proved impossible on its own. Report a timeout or error as a decline with the actual reason. Only feasible candidates become pending proposals.
3. A new message supersedes the previous pending proposal. Approval commits the pending rules and plan together and clears the pending proposal. Reset clears pending state, approved state, and conversation history and restores the baseline.
4. Run `ex-01` through the public API. Confirm the plan and active rules remain unchanged before approval. After approval, verify the full plan against the bundled checker and the case's stock checks. Reset and confirm the baseline is restored.

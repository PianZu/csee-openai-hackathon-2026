# Five-person implementation proposal

Assign one owner to each workstream. Use the [prioritized requirements](REQUIREMENTS.md) to choose what to build first.

| Owner | Workstream | First deliverable |
|---|---|---|
| 1 | Service and integration | Wire the six endpoints and implement pending proposals, approval, and reset. Exercise the workflow with a fixture rule. |
| 2 | Rule interpretation and data validation | Translate plain text into structured rules. Resolve entities and return questions or data gaps that name the cause. |
| 3 | Solver and rule execution | Apply structured rules in CP-SAT. Start with safety stock and supplier closures, then add schedules and budgets. Verify plans with the bundled checker. |
| 4 | Attachments and planner demo | Extract content from email, PDF, text, and CSV for the shared interpreter. Build a simple UI for clarification, approval, and plan explanations. |
| 5 | Evaluation and release | Run the bundled cases under Docker limits, track correctness and latency, and own the evaluation and submission checklist. |

## Agree on the contracts first

Owners 1–3 define the [shared rule format](SHARED_CONTRACT.md), including grouped constraints and data updates, the interpreter's proposal and clarification outcomes, and the solver's result for feasible, infeasible, or unfinished solves. Publish one shared fixture for “Keep 30 days of safety stock for all drinks.” The service and solver can use the fixture while interpretation is in progress. The attachment and demo owner can build against the documented message and approval endpoints.

## Integrate in stages

1. Owner 1 drives the first checkpoint with `ex-01` and `ex-07`. Verify pre-approval isolation, checker-valid plans, replacement, removal, and reset.
2. Build in parallel. Owner 3 adds reusable stock bounds, order restrictions, multiples, and aggregate caps while Owner 5 runs the relevant turns of `ex-16` as each lands. Owners 1 and 2 cover clarification, data correction, conflicts, and infeasibility with `ex-11`–`ex-13`. Owner 4 covers attachments with `ex-08`–`ex-10` and verifies grouped CSV constraints with `ex-17`.
3. Verify that `ex-14` reuses the quantity-cap operation from `ex-16`, and that `ex-15` applies capacity overrides only in the named weeks. Tune cost after checking all active rules.

## Trustworthiness checks

Owner 2 preserves source evidence and clarified intent and tests deterministic compilation against SQLite. Owner 1 retains the semantic rule, resolved constraints, and verified plan in the approval record. Owner 5 replays `ex-11` and `ex-17` to verify that the resolved scope follows the clarification or approved CSV rows, that approval gates all state changes, and that the saved rules and data reproduce the approved plan.

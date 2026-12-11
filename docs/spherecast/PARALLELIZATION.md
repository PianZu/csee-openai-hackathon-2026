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

Owners 1–3 define the structured rule format, the interpreter's proposal and clarification outcomes, and the solver's result for feasible, infeasible, or unfinished solves. Publish one shared fixture for “Keep 30 days of safety stock for all drinks.” The service and solver can use the fixture while interpretation is in progress. The attachment and demo owner can build against the documented message and approval endpoints.

## Integrate in stages

1. Owner 1 drives the first checkpoint with `ex-01`. Verify the plan stays unchanged before approval and the approved plan passes the checker.
2. Expand coverage in parallel across schedules, budgets, attachments, and difficult responses. Owner 5 runs the example suite and assigns failures to the relevant owner.
3. Run the 10-turn case early to check rule persistence, replacement, and removal. Defer cost tuning and bonus work until rule compliance is reliable.

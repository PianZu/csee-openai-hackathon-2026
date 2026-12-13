# Agnes production design

Agnes turns a planner's words into typed rule entries. CP-SAT computes the purchase plan, and code checks the proposed plan and computes its explanation. This division leaves the interpretation of business language to the model and keeps the plan calculation independently testable.

## From a message to an approved plan

1. **Read.** The service extracts numbered segments from PDF, email, text and CSV attachments. A structured model response contains the proposed additions or removals, the reading of the rule and source quotes.
2. **Verify the reading.** Code renders the rule using the resolved scope. A second model call compares it with the request, and code looks for each quote in the source text. A discrepancy triggers one reread. Remaining semantic discrepancies can prompt a question, with different handling when the planner is already answering one.
3. **Compile and diagnose.** The engine resolves selectors, reports data needed by a rule, and checks for conflicts and obvious feasibility limits. A solve can trigger additional feasibility checks against the active rules to distinguish a conflict from a rule that is infeasible on its own.
4. **Solve and check.** CP-SAT previews the plan with all proposed and active constraints. The starter checker validates the plan and the engine checks additional constraints such as warehouse-wide stock floors. Agnes offers proposals only for plans that pass.
5. **Approve.** The pending proposal contains the preview plan and proposed rule set. Approval makes them live and returns the explanation from computed cost, order and lost-sales differences. Browser approval and discard include the proposal's `run_id` to catch stale tabs. The judge uses the fixed approval endpoint.

See the [judge interface](../INTERFACE.md), [rule format](RULES.md) and [known limits](EVALUATION.md#4-known-failures).

## Reproducibility and extension

The planner uses a fixed solver seed and deterministic-time budgets, with a wall-clock safety limit. Model responses are cached against the model, prompt version, request and strict schema. The release history test reached the same active rules through two different conversation histories and produced identical plans. [Release results](../tests_core/level-4-5-results.md#ship-test)

The [compiler registry](../app/rules/kinds.py) owns each rule's compiler, compilation phase and supplier-reply policy. The [public schema](../app/rules/schema.py) and [model rule guide](../app/understand.py) define the model contract independently. A registry or engine refactor can preserve existing rule JSON and model requests. The [compatibility test](../tests_core/test_rule_registry.py) checks the model requests with an extra internal compiler registered.

## Planner workflows

The browser serves chat, attachments, plan previews and the Track A panel for planner-log findings. Track B assesses news, drafts inquiries and turns supplier replies into ordinary pending proposals through its API. Both tracks use the same compiler and approval flow. [Track A](TRACK_A_API.md) · [Track B](TRACK_B_API.md) · [Demo handoff](spherecast/HANDOFF.md)

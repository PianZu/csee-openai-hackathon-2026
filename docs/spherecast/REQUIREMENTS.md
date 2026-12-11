# Spherecast requirements and priorities

The prototype lets a supply-chain planner teach business rules in plain language, review their effects, and approve changes to a purchase plan.

P0 is the first implementation milestone. P1 completes the core challenge and submission. P2 expands coverage and improves plan quality. P3 is optional.

| ID | Priority | Requirement | Acceptance criteria |
|---|---|---|---|
| R1 | P0 | Meet the final-test interface. | A root Dockerfile serves port 8000 with 4 CPUs and 6 GB RAM. Honor `DB_PATH` and `PORT`. Use only permitted OpenAI models with the supplied `OPENAI_API_KEY`. Implement all six JSON endpoints in the final-test interface. |
| R2 | P0 | Require planner approval. | Proposals leave the active plan and rules unchanged. Approval applies the proposed change. Rules persist across turns. Replace or remove rules only on explicit planner request and approval. Reset clears conversation state and restores original data and the baseline plan. |
| R3 | P0 | Represent rules as data. | Prewritten code interprets structured rules for safety stock in days, minimum stock in units, and supplier closures. The same saved rules and data produce the same plan. |
| R4 | P0 | Handle rules that need intervention. | Return `question` for ambiguity or conflict, `data_gap` for required missing or invalid data, and `decline` for impossible or unsupported rules. Name the specific cause. Irrelevant data gaps do not block planning. |
| R5 | P0 | Return valid plans within the time limits. | Return all new order lines for weeks 1–13 after approval. The checker confirms basic constraints and active rules. Health is ready within 5 minutes. Calls finish within 5 minutes each, with 60 seconds for `GET /rules`. The final suite has a 120-minute team budget. |
| R6 | P1 | Support combined rules and multi-turn changes. | Handle warehouse-specific targets, recurring ordering windows with stock exceptions, and budgets with exclusions. Complete the 10-turn example with accumulated rules, explicit replacement, and removal. |
| R7 | P1 | Extract rules from attachments. | Accept `.txt`, `.eml`, `.csv`, and `.pdf`. Identify the relevant decision or approved rows and use the same validation and approval flow as for typed rules. |
| R8 | P1 | Explain changes and expose a planner workflow. | A planner can submit a rule, answer a clarification, review a proposal, and approve it. Explain which rule caused significant order changes and quantify the cost impact. |
| R9 | P1 | Complete the submission. | Link the evaluation, one-page decision log, and presentation in the repository README. Report results by level, typical cost and response time per rule, and known failures. Record major decisions and alternatives in the log. Demonstrate the planner workflow in the presentation. |
| R10 | P2 | Expand advanced coverage and improve cost. | Handle supplier limits for product groups absent from the schema and time-varying warehouse capacity. Aim for plan costs within 1% of reference after confirming compliance with every active rule. |
| R11 | P3 | Complete one optional bonus track. | Propose evidence-backed rules from planner behavior or turn supplied news and prepared supplier replies into rule proposals. Keep supplier inquiries as drafts and require approval for activation. |

## Verification

- Run the bundled checker and all 17 example cases under the judge's container limits. Report results per level and for the 10-turn case, which carries 15% of the automated score.
- Check approval, reset, rule replacement and removal, ambiguity, conflicts, missing data, and infeasibility. Reword representative cases to check that interpretation generalizes.
- Verify compliance before tuning cost. The automated proposal score weights rule compliance at 70% and cost at 30%. Cost credit requires compliance with all active rules.

The solver, rule schema, and planner interface are implementation choices. The judging weights are 40% unseen-rule results, 25% design and extensibility, 20% trustworthiness, and 15% demo.

[Challenge brief](challenge.md) · [Final-test interface and scoring](../../INTERFACE.md) · [Starter-kit README](STARTER_KIT.md)

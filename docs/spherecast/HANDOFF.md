# Spherecast evaluation and demo handoff

## Verified results

The official full run used GPT-6 Luna and the bundled SQLite dataset. It covered all 17 cases and 33 turns without replay. The official score was **95.86%**. **32 of 33 turns** passed rule and workflow checks.

| Level | Official points |
|---|---:|
| 1 | 2/3 |
| 2 | 7/7 |
| 3 | 4/4 |
| 4 | 7/7 |
| 5 | 2/2 |
| Long case | 9.7015/10 |

The full run's only failed turn was `ex-01`, when OpenAI returned no usable response before solving began. A subsequent targeted cold run and a warm replay both passed `ex-01`. The long case passed all rule and workflow checks and lost points on plan cost. Keep the targeted rerun result separate from the full-suite score.

The cold `ex-01` run spent about 97 seconds solving the baseline and candidate. Warm replay reused both plans and spent about 9 seconds interpreting the planner message. This measures local replay for one case. Solver hints are opt-in pending comparative results on plan cost and latency.

The integrated, uncached Docker image passed `ex-01` and `ex-17` under 4 CPUs and 6 GB RAM, scoring **2/2**. Candidate solves took approximately 83 and 85 seconds. Docker starts `app/server.py`, which runs the verified interpreter through LangGraph and shares the checkpoint service's candidate and approval lifecycle. An isolated test collector confirmed that Langfuse exports session, model, and solver spans. The smoke run used live Luna with tracing disabled, as in the final-test configuration.

## Reproduce

From the repo root, install `requirements.txt` and export `OPENAI_API_KEY` through the local environment.

```bash
python -m unittest discover -s tests -p 'test_*.py'
PYTHONPATH=. python tests/eval_interpreter.py --all-examples
```

For rapid translation checks, add `--only` with comma-separated case IDs. Add `--cache-dir /tmp/spherecast-solver-replay` only for local replay. For cold runs and Docker, keep replay disabled and omit `PLAN_USE_PRIOR_HINT` to use its default.

## Demo script

1. **Clarify a country rule.** Start a fresh conversation and submit the first planner message from `ex-11`. Show the missing-country response for Mekoralis Trading and verify that the plan stays unchanged. Give the planner’s supplied clarification, including the country correction and the rule that any matching supplier qualifies a product. If asked about Siamelle Naturals, give the supplied country confirmation.
2. **Approve the resolved rule.** Review the two stock targets and the plan impact. Approve, then show the active rule and authorized plan. The official case checks the resulting stock levels.
3. **Show a time-scoped override.** In a fresh conversation, use `ex-15` to reduce Hamburg's capacity to 40% in weeks 7–10. Review the resolved 34,400-unit limit, order-line changes, and cost difference before approving.

The case files contain the exact planner messages and follow-up answers. The HTTP workflow is documented in [INTERFACE.md](../../INTERFACE.md).

## Decisions

- **Structured model output → deterministic constraints.** Luna interprets the planner’s language. The compiler resolves catalog IDs and checks missing data before CP-SAT enforces the rules. We chose structured rules over free-form generated solver code so the approved rule can be inspected and replayed.
- **Solve candidates before approval.** A pending plan and its rules stay together. Approval promotes both. We chose to prove feasibility before asking the planner to approve so an infeasible proposal cannot become active.
- **Use feasibility-only conflict diagnosis.** A standalone feasible plan is sufficient to distinguish a conflict from an impossible rule. Optimization remains in the candidate-plan path, and an inconclusive solve cannot prove a conflict.
- **Keep replay local and opt-in.** Replay accelerates repeated translation checks and retains original solve metrics. The final evaluation must measure fresh solver performance.

# CLAUDE.md

Repository for the CSEE x OpenAI Hackathon 2026 (Munich, 11–13 Dec 2026). Our team works on the **Spherecast** challenge: teach Agnes, an AI supply chain manager, new business rules in plain language, store them as data, and apply them to the purchase plan.

## Challenge context

All challenge material lives in [`docs/`](docs/). Overview: [`docs/README.md`](docs/README.md).

- **Read [`docs/spherecast/SUMMARY.md`](docs/spherecast/SUMMARY.md) before working on anything.** It covers the goal, ground rules, difficulty levels, starter kit, scoring and deliverables.
- `docs/spherecast/challenge.md` is the official challenge text. The PDFs are the raw originals and the source of truth. Consult them when the summary is not specific enough or sources disagree.
- Don't edit the PDFs or `challenge.md`. If the summary turns out to be wrong or incomplete, fix `SUMMARY.md`.

## Non-negotiables from the challenge

- Rules are data. The AI must not write or run new code for a rule; read-only queries are allowed.
- Same rules + same data → same plan (reproducible).
- Nothing goes live without planner approval.
- Never return a wrong plan as if it were correct: ask about unclear or conflicting rules, report missing data, decline impossible rules. But don't ask or decline when a rule is clear and possible.

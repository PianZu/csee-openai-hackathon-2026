# Spherecast — Teach Agnes Business Rules (Summary)

Condensed briefing for humans and AI agents. Sources: `challenge.md` (same text as `challenge.pdf`), `CSEE x Spherecast Challenge Kickoff.pdf`. The raw files remain the source of truth; the starter kit README defines the data model and interface.

## Goal in one sentence

Build the part of Agnes (Spherecast's AI supply chain manager) that lets a planner state a business rule in plain language, stores it as **data**, checks it, and makes the purchase plan obey it at the lowest cost, or honestly asks or declines when it cannot.

## About Spherecast (context)

- YC S24, ~10 people, New York. Forecasts demand and plans purchasing, production and logistics for consumer goods (CPG) brands.
- Five layers: data infrastructure → forecasting → real-time optimization (Gurobi) → simulation → **Agnes, the AI layer**. This challenge is "a small layer 05 on top of a solver that we give you".
- Problem: rules live in emails, PDFs, spreadsheets and heads. Example from the kit: a supplier email saying the Kassel plant is closed 25 Jan – 7 Feb 2027 → no orders in weeks 4–5.

## Hard constraints (ground rules)

- **Rules are data.** The AI saves each rule as a data entry (e.g. JSON). Code written *before* the test interprets it. The AI may **not** generate and run code for a rule; read-only data queries are fine.
- **Rules stay active.** A new rule replaces an older one only if the planner says so. If two rules cannot both hold, ask.
- **Reproducible.** Same rules + same data → same plan.
- **Approval first.** Propose, then wait for planner approval (the test script plays the planner and approves).
- **No code changes during the final test**, by you or your AI.

## The pipeline to build

1. **Understand** a rule from a sentence or buried in a long document (email, PDF, meeting notes).
2. **Represent** it as data built from general, composable parts. *This representation is the central design decision.*
3. **Check** it against the data and all active rules.
4. **Apply** it so the plan obeys it at lowest cost.
5. **Explain** which orders changed, by how much, at what cost, and because of which rule.
6. **Recognize limits:** ask if unclear or conflicting, decline if unsupported.
7. **Handle imperfect data:** if a rule depends on a missing or wrong value (e.g. supplier without country, missing lead time), report it or create an alert; never guess or silently skip. Gaps no active rule needs must not block the plan.

## Five difficulty levels

| Level | Difficulty | Example |
|---|---|---|
| 1 Simple | One rule, one group | 30 days safety stock for all drinks |
| 2 Combined | Conditions, timing, exceptions; replace/remove | Order from Supplier A only every 2nd week from week 1, except products with < 10 days of stock |
| 3 Documents | Rule hidden in long text | One relevant sentence in an email thread or policy PDF |
| 4 Difficult | Unclear, conflicting, impossible, missing data → **ask, don't guess** | Max 14 days of stock while a 45-day safety stock is active |
| 5 New concept | Something the data model doesn't have → **tests your design** | Coconut harvest caps Supplier C at 3,000 units this quarter; buy the rest elsewhere |

No team is expected to solve every level-5 case.

## Starter kit

- **Dataset:** SQLite + ERD. 30 products, 6 suppliers, 2 warehouses, 13 weeks, with undisclosed gaps and errors.
- **Planning program:** Python + CP-SAT, basic plan only, no custom rules. You may extend, rewrite or replace the solver.
- **15 example cases** across all levels, with expected reaction and plan checks.
- **Checker + test script:** the final test uses the same two programs; score yourself anytime.
- **Interface + skeleton:** six HTTP calls and a Dockerfile; a minimal service that already speaks the interface. The interface is the only fixed point.
- **Bonus data:** planner-override log (track A), news items + one prepared reply per supplier (track B).

## Final test and scoring

Run on unseen rules (about **twice as many cases** as the kit, with other rules and documents). Per rule the system returns a **plan + explanation**, a **question**, or a **decline**. Plans are checked for obeying all active rules and for cost vs. a reference (not line by line).

| Your system | Result |
|---|---|
| Applies the rule correctly | Full points |
| Asks about unclear/conflicting rule, reports missing data, or declines impossible rule | Full points |
| Asks or declines although the rule is clear and possible | No points |
| **Returns a wrong plan as if it were correct** | **Points deducted** |

→ A confident wrong plan is the worst outcome. But over-asking also scores zero.

## Judging weights

| Criterion | Weight |
|---|---|
| Results on unseen rules | 40% |
| Design and extensibility (composable parts, cheap to add a new concept) | 25% |
| Trustworthiness (explanations, useful questions, honest declines, data gaps reported) | 20% |
| Demo (practical value for a planner) | 15% |

UI polish is not a priority.

## Bonus tracks (optional, pick one, only counts for design, trust, demo)

- **A: Rules nobody wrote down:** mine the planner-override log for patterns (e.g. "always cancel Supplier A in August"), propose them with evidence, never auto-activate.
- **B: External signal → rule:** news item (e.g. poor sugar harvest) → warn planner → draft supplier inquiries (drafts only, never send to real addresses) → read prepared replies → extract constraints (e.g. "max 100 t/month") → propose as rules.

## Deliverables

- Working prototype behind the final-test interface, plus a simple way to talk to it (e.g. chat).
- Own evaluation: test method, results per level, typical cost and latency per rule, known failures.
- One-page decision log: main decisions, rejected alternatives, why.
- Presentation (incl. bonus track if chosen).
- **Hand in one link to your Git repository.**

Technology is free (any models, frameworks, hosting). Coding agents are allowed, but every team member must be able to explain the code.

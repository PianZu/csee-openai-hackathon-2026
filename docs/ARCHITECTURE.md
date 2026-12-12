# Architecture and decisions of the core

This page explains how the core of Agnes works and why we built it this way. Agnes is the service that learns
purchase-planning rules from plain language and applies them to the plan. The core is everything behind the six
HTTP calls of [`INTERFACE.md`](../INTERFACE.md): reading a rule, checking it, solving the plan and replying. The
demo UI and the bonus tracks are not part of the core.

Related pages: [`DECISIONS.md`](DECISIONS.md) (one-line decision log), [`EVALUATION.md`](EVALUATION.md) (results),
[`../tests_core/core-selection.md`](../tests_core/core-selection.md) (why this core ships).

## 1. The guiding principle

**The model handles language. Code handles facts.**

The scoring decides the design. A wrong plan presented as correct costs −0.5 points. A needless question scores 0.
So every judgement that code can prove from the data must not depend on the model. The model only translates
words into a fixed rule format. Code resolves names, finds data gaps and conflicts, solves the plan and writes
the reply. Code gives the same result every time, can be tested without an API key and cannot invent a number.

## 2. What happens with one message

```
POST /message (text + files)
  1. ingest      files -> numbered segments (.eml, .pdf, .txt, .csv)
  2. understand  model call -> rule entries (structured output), each with a verbatim quote
  3. verify      code renders each entry from what it resolves to; a second model call compares it with
                 the planner's words; on a mismatch, understand runs once more with the findings
  4. compile     code resolves names, weeks and values; reports unknown names, data gaps, overlaps
  5. precheck    code finds provable conflicts with active rules before any solve
  6. solve       CP-SAT with all active rules + the new rules; the checker validates the result
  7. diagnose    if the solve is infeasible: find which rules conflict (question) or none (decline)
  8. reply       proposal | question | data_gap | decline, text from templates and plan facts
POST /approve -> the proposal becomes the live plan. GET /plan never changes before that.
```

| Module | Responsibility |
|---|---|
| `app/main.py` | FastAPI service, the six HTTP calls |
| `app/agent.py` | Conversation state, the flow above, open questions, pending proposal, approval |
| `app/ingest.py` | Splits attachments into numbered segments; checks that a quote exists word for word |
| `app/understand.py` | The one "understand" model call and its prompt |
| `app/verify.py` | Renders an entry from code and runs the "verify" model call |
| `app/llm.py` | OpenAI client: strict structured outputs, cache, fallback model |
| `app/rules/schema.py` | The rule format (kind, selector, weeks, params, unless) |
| `app/rules/kinds.py` | Registry of 17 rule kinds: validator and compiler for each |
| `app/rules/resolve.py` | Turns names, countries, categories and dates into IDs and weeks |
| `app/rules/engine.py` | Compiles a rule set in a fixed order and solves it |
| `app/planning/model.py` | The CP-SAT model: the basic plan plus one constraint type per check type |
| `app/data_audit.py` | Read-only audit of the data: missing or wrong values |
| `app/explain.py` | Reply and explanation text from templates |

## 3. Decisions

Each decision states what we chose, what we rejected and why. They are grouped by topic, roughly in the order we
made them.

### 3.1 Structure

**One pipeline, not several agents.** We considered four agents: an understander, a storage agent, an
independent reviewer that re-checks until the rule is consistent, and an applier that explains. We kept the
roles but made most of them code. Only "understand" and "verify" are model calls. A reviewer agent cannot prove a
conflict or a data gap; the solver and the data audit can. More agents add cost, latency and variance, but no
facts.

**Rules are data: kind + selector + weeks + params + unless.** A rule entry names one of 17 kinds (for example
`min_stock`, `order_limit`, `sum_limit`, `price_change`) and fills fixed fields. Each kind has a validator and a
compiler to solver constraints. The kinds map to the check types and data-change types of the checker, so an
unseen rule is a new combination of known parts. The model never writes code. A new concept costs one kind
entry, not a new pipeline.
Rejected: free-form JSON per rule, model-written constraint code, one kind per example case.

**State in memory, no external database.** We considered storing rules in Supabase. The interface has `/reset`
and one test session at a time, so persistence adds a failure point and no points. Approved rules live in the
service; `data/db.sqlite` is never changed.

**Data corrections are rules too.** "The lead time of X is 3 weeks" becomes a `lead_time_change` entry that is
applied in memory. So reset, replace, remove and reproducibility work the same way for data and for limits.

### 3.2 Building order

**The rule engine came first, before any model call.** We wrote the rule JSON for all 17 example cases by hand
(`tests_core/test_golden.py`) and made the engine pass the checker with it. This separates two questions: "does
the rule logic match the checker?" and "did the model read the text correctly?". Each failure since then has
had one clear place.

### 3.3 When Agnes asks, reports or declines

**Questions only on provable triggers.** Code asks or declines only for: an unknown or ambiguous name, a product
in two scopes with different values, a data gap that the rule needs, an infeasible solve, or the model's explicit
"too vague" or "no kind fits". The model is told not to ask about data, conflicts or feasibility, because code
checks them. Result: 26 of 26 reworded rules gave the same outcome as the original.

**Data gaps per rule, not at start.** A read-only audit finds missing countries, missing lead times, a shelf life
of 0 and price outliers. A gap is reported only when an active or proposed rule needs it. A gap that no rule
needs never stops the plan.

**Conflicts are named.** If the solve is infeasible, code removes rules one at a time to find which ones conflict.
Named rules lead to a question; no rule involved leads to a decline. When a data gap and a conflict come
together, the reply names both.

### 3.4 Reading the planner correctly

**Documents are split in code.** E-mail threads, PDF pages, numbered paragraphs and CSV rows become numbered
segments. The model must quote the binding sentence, and code checks that the quote exists word for word. The
quote is stored with the rule, so the planner can see where each rule came from.

**A verify step before every solve.** Code checks can all pass while the model has misread a week or a value.
So code renders each entry from what it resolves to (product names, blocked weeks, values, exception), and a
second model call compares this with the planner's words, field by field. On a mismatch, "understand" runs once
more with the findings. Only a mismatch that remains becomes a question, and never while the planner answers a
question. Probe: 22 of 22 correct readings pass; 75 of 75 one-field errors are flagged.
Rejected: a second independent reading with a vote (twice the cost, and the two readings can share the same
error).

### 3.5 Planning

**CP-SAT with deterministic time.** The solver uses deterministic time limits (counted in solver work, not wall
time), 4 workers and a fixed seed. The same data and rules give the same plan on any machine.

**Hints and candidates for a low cost.** The first solve starts from the basic plan. A second, longer solve runs
only if the proven gap is above 1 %, and starts from the approved plan. The basic plan and the approved plan are
also candidates as they are. The cheapest plan that passes the checker wins. This brought the long case from
2.1–2.5 % above the reference cost to 0.2–1.5 %.

**The checker is the last gate.** Every plan goes through the same checker that the final test uses. A plan
that fails it is never proposed.

**Nothing goes live without approval.** A proposal is held as "pending". Only `POST /approve` makes it the live
plan.

**A time budget per call.** One call has at most 230 s (the limit is 300 s). The refine solve gets only the time
that is left.

### 3.6 Model and replies

**Model `gpt-6.2-sol`, effort medium, fallback `gpt-5.6-sol`.** Strict structured outputs remove parse errors.
A cache keyed by prompt version and input makes a repeated message free and identical. The key comes only from
`OPENAI_API_KEY`.

**Replies from templates.** Code computes a fact sheet: rule text, cost change by part, lost sales, changed
orders. The reply is built from it, so a reply cannot state a number that the plan does not contain.
Model-written prose is left for the demo ([`DEMO.md`](DEMO.md)).

### 3.7 Guarding against overfitting

**A frozen hold-out set and changed data.** We wrote 20 new cases before the verify and cost changes and ran them
only as a final check, also on a copy of the database with renamed suppliers and changed prices. Equal scores on
both (90.4 % and 90.0 %) showed that nothing depends on example names or prices.

**Generic fixes only.** A failure is fixed only when the cause is a general bug. Each fix is one commit with a
paired test: one test for the fixed behaviour and one for a case that must not change. No case names, IDs or
example phrases go into code or prompts.

### 3.8 Choosing the core that ships

The team had two cores: a LangGraph agent on `main` and this core on `implementation-2.0`. We chose with a rule
written before any result:

1. Safety gates first: no premature activation, a working interface, valid plans, reproducible plans, no call
   over 240 s.
2. The official weighting (ordinary cases 85 %, long case 15 %), compared turn by turn.
3. A core leads only with a margin of 5 points.

Both scored 73.8 % on a 23-turn screen. Without the two diagnostic cases, this core led by about 9.5 points.
The **history test** decided it: the same rules, reached once directly and once through an add, a replace and a
remove, must give the same plan. The LangGraph core gave 133 different order lines; this core gave identical
plans. We then made 10 generic fixes against 54 extra turns (baseline 82.1 %). The finalist passed all release
gates: example cases 100 %, a blind sealed pack 100 % after one fix, identical plans, slowest call 166 s.
Details: [`core-selection.md`](../tests_core/core-selection.md).

## 4. Known limits

- A concept with no rule kind is declined. Example: a minimum over all products of a warehouse.
- On long conversations with many rules, the plan cost can be up to about 1.5 % above the reference.
- State is kept in memory. A restart loses the approved rules.

# Design draft: Agnes rule layer

Status: draft for team review. Research on determinism and reliability: [`research/determinism-and-reliability.md`](research/determinism-and-reliability.md).

## 1. Principle

**The LLM handles language. Code handles facts.**

The LLM does only what needs language understanding: find the rule in a text, map words to the fields of a rule entry, and list what is unclear. Every step that code can do from the data runs as deterministic code. Deterministic code gives the same result each time, can be tested without an API key and cannot invent a number. This protects the two most expensive outcomes: a wrong plan presented as correct (−0.5) and an unnecessary question (0).

## 2. How the design serves each judging criterion

| Criterion (weight) | What the jury looks for | How the design answers it |
|---|---|---|
| Results on unseen rules (40%) | Correct plans, questions and declines | Deterministic validators decide data gaps, conflicts and feasibility. The LLM cannot produce a plan directly. Every proposal is solved and self-checked before it is sent. Regression suite with reworded cases. |
| Design and extensibility (25%) | General parts that combine; little effort for a new concept | A rule is *constraint kind + selector + time window + exception + lifecycle*. A new concept is one new kind or one new selector field, registered in one place (schema, compiler, validator, explainer template). `GET /rules` shows the composition. |
| Trustworthiness (20%) | Clear explanations, useful questions, honest declines, no invented results, data gaps reported | Every number in a reply comes from code. Questions name the entity and give options. Declines give the reason found by the solver. Data gaps name the row and field. Each rule stores its source quote. |
| Demo (15%) | Convincing story with practical value for a planner | Deferred until the core is done. The chat page, model-written explanation prose, the demo story and bonus tracks A and B are described in [`DEMO.md`](DEMO.md). |

## 3. Pipeline

`LLM` marks the only two model steps. Everything else is code.

```
POST /message
  1  Ingest            code   extract text per file type; split e-mail threads into messages; parse CSV into rows
  2  Pre-resolve       code   find known entity names (products, suppliers, warehouses, categories),
                              dates, week numbers and numbers in the text; build a context block
  3  Understand        LLM    structured output (strict JSON schema): intent + rule entries
                              + source quote + list of open points; read-only lookup tools
  4  Normalize         code   canonical form: dates → weeks, "every second week from week 1" → week list,
                              percentages → absolute values, sort lists, fill defaults
  5  Ground            code   each source quote must appear in the input text; each referenced entity
                              must exist; else → retry once, then question
  6  Resolve           code   selector → concrete IDs (products, suppliers, warehouses, lanes)
  7  Validate          code   a) data needed by the rule missing or invalid    → data_gap
                              b) a product falls into two scopes with different values → question
                              c) conflict with an active rule (interval logic)  → question
                              d) quick bound check (for example, days of stock vs. capacity) → decline
                              e) preview solve: infeasible → decline with the cause
  8  Verify            LLM    back-translation: describe the resolved rule in words without the original
                              text; code compares key facts (entities, numbers, weeks, operator);
                              mismatch → question
  9  Self-check        code   run our own copy of the checker logic on the preview plan for every active rule
 10  Route             code   choose the reply type and build the text from templates + values
                              store the pending proposal with its preview plan

POST /approve
 11  Activate          code   pending rule → active; apply replace/remove
 12  Return plan       code   the stored preview plan (no second solve)
 13  Explain           code   plan difference → template text (an optional LLM rewording may not add numbers)
```

### Deterministic steps, and why each one exists

| Step | Replaces what an LLM would otherwise do | Failure it prevents |
|---|---|---|
| Ingest: e-mail split, CSV rows, PDF text | Reading raw files | Missed sentence in a quoted reply; CSV rows with status "draft" or "cancelled" applied |
| Pre-resolve entity names | Guessing IDs | Product names spelled differently; "coconut products" (name match: Coconut Chips, Coconut Water, Coconut Milk) |
| Date → week conversion | Calendar arithmetic | 25 Jan – 7 Feb mapped to the wrong weeks |
| Canonical normalization | Different JSON for the same rule | Non-reproducible rule entries, false conflicts |
| Quote grounding | Trusting the model | Invented rules from a document |
| Data-gap scan per rule | Noticing missing values | Guessing Mekoralis's country, using "TH" without asking |
| Interval conflict check | Judging conflicts | Missing "max 30 days" vs. "min 45 days for snacks" |
| Bounds + preview solve | Judging feasibility | Proposing 90 days of safety stock |
| Self-check with checker logic | Hoping the compiler is right | A compiler bug shipping a wrong plan |
| Templated texts | Free-text answers | Missing `mention` words; invented numbers in explanations |

### Reproducibility

- Solver: fixed seed and deterministic time limit, plus a separate wall-clock safety limit for the 5-minute call limit. An open OR-Tools issue reports different solutions with multiple workers even with a fixed seed. **To do:** solve the same rules 5 times in Docker with `--cpus=4`. If the plans differ, use 1 worker and check that the solve still fits the time limit.
- Decline explanations: each rule's constraints get an assumption literal. An infeasible preview solve runs again with 1 worker and returns the rule IDs that cannot hold together.
- LLM: seeds are best effort and the Responses API has no `seed`, so LLM calls are **not** reproducible. Therefore the **canonical rule JSON is the unit of reproducibility**. The stored rule, not the LLM call, defines the plan.
- Cache validated LLM output by a hash of (prompt version, model, schema, input text, files, active rules), so a repeated message gives the same rule entry.
- Strict schemas guarantee shape, not facts. Steps 4–7 check every value in code.

## 4. Rule entry (draft)

```json
{
  "id": "R3",
  "kind": "min_stock",
  "selector": {"products": {"category": ["Snacks"]}, "warehouses": ["Hamburg"]},
  "params": {"days": 25},
  "weeks": {"from": 1, "to": 13},
  "unless": null,
  "lifecycle": {"replaces": [], "status": "active"},
  "source": {"text": "Snacks need 25 days of safety stock in Hamburg.", "file": null},
  "resolved": {"product_ids": [1, 2, 3, 4, 5, 6], "warehouse_ids": [1]}
}
```

Constraint kinds (first set, covers all 17 examples and the checker's check types):

| Kind | Meaning | Examples |
|---|---|---|
| `min_stock` | End stock ≥ N days or N units | ex-01, 03, 05, 09, 11, 13, 17 |
| `max_stock_on_arrival` | Start stock ≤ N days in weeks with a new arrival | ex-12, ex-16 |
| `order_block` | No order lines in the given weeks (closure, rhythm), with an optional `unless` stock condition | ex-02, 04, 07, 08, ex-16 |
| `sum_limit` | Sum of quantity, spend or number of orders ≤ / ≥ value over a selection | ex-06, 14, ex-16 |
| `line_multiple` | Order line is a multiple of N | ex-10, ex-16 |
| `order_size_min` | Order total ≥ N units | checker type, no example yet |
| `data_override` | Change price, lead time, MOQ, capacity, demand (optionally per week) | ex-15 |

Selectors combine with AND: product IDs, names, categories, name match, supplier attribute (for example country); supplier IDs; warehouse IDs. Each part is one field, so "snacks from Thai suppliers in Munich" needs no new code.

**Adding a new concept** = one entry in the kind registry with four functions: `schema`, `validate`, `compile` (CP-SAT), `explain`. This is the extensibility story for the jury.

## 5. Replies

| Type | Text must contain |
|---|---|
| proposal | Rule in plain words, resolved scope (names), source quote, expected effect (orders changed, cost difference) |
| question | The cause by name (product, supplier, rule ID, value) and concrete options |
| data_gap | Table, row, field and why the rule needs it; offer: the planner gives the value |
| decline | The reason (solver or bound) by name; a suggestion that would be possible |

## 6. Open decisions

- Rule entry details: one entry per sentence or per scope? (ex-05 is two rules from one sentence.)
- Replace semantics: when does a new rule replace an old one without the word "replace"? (Ground rule: only when the planner says so.)
- Explanation wording by LLM, or templates only?
- Bonus track A or B: A (decision log #14), then B as well (decision log #15).

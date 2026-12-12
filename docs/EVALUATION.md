# Evaluation

This page explains how we tested Agnes and what the results are. It covers the results per level, the cost and
response time per rule, and the failures we know about.

## Test sets

| Set | What it checks | Source |
|---|---|---|
| Example cases | The 17 cases from the kit (33 turns), scored by `tests/run_tests.py` and `tests/checker.py` | `examples/cases/` |
| Hold-out cases | 20 new cases (26 turns) at all 5 levels, written and frozen before the last changes. New wording, other products, suppliers and weeks, kinds that the examples do not use, and short documents | `tests_core/holdout/` |
| Changed-data run | The hold-out cases on a copy of the database with renamed products, suppliers and countries and changed prices and lead times. It catches a hidden dependence on the example data | `scripts/make_variant_db.py` |
| Reworded variants | 26 rewordings of 13 example rules (casual, other order, synonyms). The outcome must be the same as for the original | `scripts/try_understand.py` |
| Kind probes | 17 single rules, one per rule kind | `tests_core/` probes |
| Trust probes | 11 rules that must give a question, a data gap or a decline, and rules that must not | `tests_core/` probes |
| Verify mutation probe | 22 correct readings plus 75 readings with one field changed (days, weeks, supplier, missing exception, min/max swapped) | `scripts/probe_verify.py` |
| Unit tests | Rule kinds, golden rules for all examples, agent flow with a fake model | `pytest tests_core` (66 tests) |

The hold-out expectations come from our own rule compiler, and the reference costs come from our own solver with a
longer time limit. They can sit slightly above the true optimum, so the hold-out cost scores are a little optimistic.

## Results on the example cases

Run in Docker with the final-test limits (`--cpus=4 --memory=6g`), an empty model cache, model `gpt-6.2-sol`
(effort medium).

| Level | Turns | Points | Score |
|---|---|---|---|
| 1 Simple | 3 | 3.0 | 100 % |
| 2 Combined | 7 | 7.0 | 100 % |
| 3 Documents | 4 | 4.0 | 100 % |
| 4 Difficult cases | 7 | 7.0 | 100 % |
| 5 New concept | 2 | 2.0 | 100 % |
| Long conversation (ex-16) | 10 | 10.0 | 100 % |
| **Total** | **33** | **33.0** | **100 %** |

The run before the verify step and the cost-gap change scored 99.9 %: ex-16 turns 9 and 10 were 2.1 % and 2.5 %
above the reference cost. With the approved plan as a second hint, the ex-16 gaps are 0.2–1.5 % (all turns score
full points or close to it).

A local regression after the data-gap fix (warm model cache) scored 100.0 % again (ex-16: 9.98 of 10), with the
longest reply at 106 s.

## Release run of the shipped core

After the core selection (see [`tests_core/core-selection.md`](../tests_core/core-selection.md)), we made 10 generic
fixes against 54 extra turns (`evals/extra`, baseline 82.1 %). The finalist `cb82ff1` ran alone with the
final-test limits: example cases 100 %, sealed pack 100 %, identical plans in the history test, slowest call
166 s, about 73 s per turn.

## Results on the hold-out cases

Run locally with the same model and solver settings, on the original data and on the changed-data copy.

| Level | Turns | Original data (first run) | Original data (after fix) | Changed data (first run) | Changed data (after fix) |
|---|---|---|---|---|---|
| 1 Simple | 3 | 3.0 | 3.0 | 3.0 | 3.0 |
| 2 Combined | 8 | 8.0 | 8.0 | 8.0 | 8.0 |
| 3 Documents | 3 (2 on changed data) | 3.0 | 3.0 | 2.0 | 2.0 |
| 4 Difficult cases | 8 | 5.5 | 6.0 | 5.5 | 6.0 |
| 5 New concept | 4 | 4.0 | 4.0 | 4.0 | 4.0 |
| **Score** | | **90.4 %** | **92.3 %** | **90.0 %** | **92.0 %** |

The first run is the honest number for unseen rules: it ran before any change based on hold-out results. After the
first run we fixed one generic bug (see ho-14 below). We tuned no prompt on the hold-out set.

The example score is 100 % and the first hold-out score is about 90 %. All points lost are at level 4. Both data sets
lose the same turns in the same way, so nothing depends on the example names, IDs or prices.

Spec corrections before the first run: we wrote the ho-11 expectation without the missing country of one supplier.
Our own design (decision 5) requires a data-gap report there, so we added the data gap to the expected replies and
the country to the planner's answer, as in example ex-11.

Weak tests: the caps in ho-06 and ho-19 do not bind in the basic plan, so a reading that is too loose would also
pass.

## Other probes

| Probe | Result |
|---|---|
| Reworded variants | 26 / 26 give the same outcome as the original. Verify flags 0 variants and 0 originals. |
| Kind probes | 16 / 17. The miss: "30 days of safety stock for all products of supplier X" where one lane of X has no lead time. Agnes proposes the rule; the probe expected a data-gap report. A min-stock rule does not use the lead time, so the proposal is defensible. |
| Trust probes | 11 / 11 (questions, data gaps and declines where expected, plans where the rule is clear) |
| Verify mutation probe | 22 / 22 correct readings pass; 75 / 75 one-field mutations are flagged |
| Reproducibility | ex-16 run twice in parallel under CPU load: identical plan hash on every turn |

## Cost and response time per rule

| Measure | Value |
|---|---|
| Startup (basic plan ready) | 63 s |
| Typical rule turn (understand + verify + solve + explanation) | 50–70 s |
| Slowest call | 179 s (ex-16, limit 300 s) |
| All 17 example cases | 43 min (limit 120 min) |
| Peak memory | 628 MiB (limit 6 GB) |
| Model calls per rule | 1 understand + 1 verify (+1 retry only on a mismatch) |
| Understand call | median 6.6 s (max 16.5 s), ~4,800 input and ~500 output tokens |
| Verify call | median 1.6 s (max 4.8 s), ~2,000 input and ~40 output tokens |
| Model tokens per rule turn | ~7,200 input and ~670 output tokens (53 hold-out turns, empty cache) |
| Hold-out reply time | median 38 s, max 106 s |

Most of the time per turn is the solver. It uses deterministic time limits, so the plan does not depend on the
machine speed. A log warning shows if a solve ever stops on the wall-clock safety limit (0 times in the final run).

## Known failures and limits

From the hold-out runs:

- **ho-11 and ho-13 are fixed** (commits `db71e94`, `a67d579`). The two entries below describe the failures before the fix.
- **Warehouse-wide minimum (x-23).** No rule kind holds a minimum over all products of a warehouse. Agnes declines, but does not name the warehouse capacity as the cause.
- **ho-11, a second question in the answer turn (−1 point).** The planner answers the first question (overlap of
  two countries). Agnes then asks a new question: should "products from Poland" include products that also have a
  supplier in a third country? The planner says "apply as written", and the plan is then correct. Agnes should
  ask all its questions in the first round, or use the literal reading.
- **ho-13, the second problem is not named (−1 point).** A supplier block conflicts with an active minimum (expected:
  a question that names the conflict). The block also makes a product depend on a supplier with a wrong price
  (195 euros against a median of 1.71 euros). Agnes reports only this data gap. The report is true, but the reply
  names only the first problem it finds.
- **ho-14, fixed.** "Do not order from Vietnamese suppliers" matched no supplier, because the only supplier that can
  be Vietnamese has no country in the data. Agnes asked a vague question ("covers no pairs") instead of reporting
  the missing country. Now an empty scope that comes from missing or wrong data is reported as a data gap, and
  the verify step does not treat a data gap as a misreading.

General limits:
- Rules that need a concept with no rule kind are declined ("no kind fits"). Supporting a new concept needs a new
  kind (schema, validator, compiler, explanation).
- Plan cost can be up to ~1.5 % above the reference on long conversations with many active rules. The cost score
  is full only at a gap of 1 % or less.
- State is kept in memory. A restart of the service loses the approved rules.

# Evaluation

How we tested Agnes, what came out, what one rule costs, and where it still goes wrong.
The live evaluations used `gpt-6.2-sol` with medium reasoning effort and `gpt-5.6-sol` as fallback.

## How we tested

- **Example cases.** The 17 cases from the kit (33 turns), scored with the official `tests/run_tests.py` and
  `tests/checker.py`. Fresh `docker build`, one container, `--cpus=4 --memory=6g`, as in the final test.
- **Hold-out cases.** 20 cases of our own (26 turns) at all five levels, written and frozen before the last
  round of fixes. New wording, other products and suppliers, short documents. We ran them a second time on a
  copy of the database with renamed products, suppliers and countries and changed prices and lead times, to
  catch anything that only works on the example data.
- **Blind packs.** Someone who saw only the challenge docs, the case format and a read-only database wrote two
  packs. We fixed against the first one (8 cases, 17 turns). The second one (5 cases, 8 turns) was run once and
  not used for fixing.
- **Probes.** 26 rewordings of example rules (must give the same result), one rule per rule kind, 11 trust
  probes (must ask, report missing data or decline, or must not), and 97 readings for the verify step
  (22 correct, 75 with one field changed).
- **Unit tests.** `pytest tests_core`, 144 tests.
- **History test.** The same rules reached in two different orders must give the same plan.

The hold-out expectations come from our own rule compiler, and the reference costs from our own solver with a
longer time limit. So the hold-out cost scores are a bit optimistic.

## Results per level

| Level | Example cases (Docker) | Hold-out, first run | Blind pack, run once |
|---|---|---|---|
| 1 Simple | 3 / 3 | 3 / 3 | - |
| 2 Combined | 7 / 7 | 8 / 8 | 2 / 2 |
| 3 Documents | 4 / 4 | 3 / 3 | 1 / 1 |
| 4 Difficult cases | 7 / 7 | 5.5 / 8 | 2 / 2 |
| 5 New concept | 2 / 2 | 4 / 4 | 3 / 3 |
| Long conversation (ex-16) | 10 / 10 | - | - |
| **Total** | **33 / 33 (100 %)** | **23.5 / 26 (90.4 %)** | **8 / 8 (100 %)** |

- The hold-out number is from the first run, before we changed anything because of it. On the changed database
  it was 90.0 %, with the same turns lost in the same way. All lost points were at level 4.
- On the first blind pack we went from 68 % to 100 % with four general fixes (each with a unit test).
- The history test gave identical plans, and the plan never changed before `/approve`.

The recorded live public-case run was on `f6df94b`. The first-run Level 4/5 confirmation score belongs to `fd0b6c5`. [Release results](../tests_core/level-4-5-results.md)

The later compiler-registry refactor on `316d3f8` passed 144 tests and the key-free Docker judge check. The offline comparison matched 69 model requests and 30 compiled solver models against its parent. [Contract regression](../tests_core/test_rule_registry.py)

## Cost and time per rule

| | Value |
|---|---|
| Model calls per rule | Typically one interpretation and one verification. A discrepancy can trigger a reread and another verification. |
| Tokens per rule | about 7,200 in and 670 out (mean over 53 turns, empty cache) |
| Understand call | median 6.6 s, max 16.5 s |
| Verify call | median 1.6 s, max 4.8 s |
| Reply time per turn | median 38 s, max 106 s (hold-out, local) |
| Example cases in Docker | 38 min for all 17 (limit 120), slowest case 164 s, no call near 300 s |
| Start until the basic plan is ready | about 60 s on a quiet machine, up to 150 s on a busy one |
| Peak memory | about 630 MiB (limit 6 GB) |

Most of the time goes to the solver, not the model. Model answers are cached, so the same message costs
nothing the second time.

## Known failures

Seen in our runs:

- **Cost on long conversations.** With many active rules the plan can be up to about 1.5 % above the
  reference. Full cost points need 1 % or less.
- **New limit on top of an old one.** "Never more than 2,500 units per line" while a 3,000 limit is active
  gives a question (replace or add?) instead of a plan. The question is fair, but a case that expects a plan
  loses the turn.
- **Missing lead time.** "30 days of safety stock for supplier X" where one lane of X has no lead time:
  Agnes proposes the rule, our probe expected a data gap report. Defensible, but not what we wanted.
- **Busy machine.** If the solver hits its wall-clock limit before its deterministic limit, the plan can
  depend on the machine speed. We saw this on a laptop with other services running, never in the Docker runs.
- **No rule kind fits.** A rule that needs a concept we have no kind for is declined.
- **Source quotes in chat.** A quote that remains unmatched after a reread can reach a proposal if the verifier reports no semantic discrepancy. Supplier-reply proposals require a matching quote.
- **Restart.** State is in memory, so a restart loses the approved rules.
- Two hold-out failures are fixed: a second question in an answer turn (ho-11), and naming only the first of
  two problems (ho-13). Two hold-out caps (ho-06, ho-19) do not bind in the basic plan, so those tests are weak.

Found in a code review, not seen in a test run yet (details in [`potential_bugs.md`](../potential_bugs.md)):

- An "all suppliers in country X" answer is not carried to the matching "all others" rule.
- After a long failed solve, the diagnosis step could push a call past 5 minutes.
- The verify step checks each new rule alone, without the active rules.
- A lost-sales limit given as a percentage is read as 0.
- A large fixed minimum on a product with low demand can look infeasible.

The bonus tracks (planner log, outside signals) are not part of the final test. They have their own unit tests
and were checked in Docker, see [`TRACK_A_API.md`](TRACK_A_API.md) and [`TRACK_B_API.md`](TRACK_B_API.md).

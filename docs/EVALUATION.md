# Evaluation

This page answers the four parts of the required evaluation: how we tested Agnes, the results per level, the
typical cost and response time per rule, and the failures we know about.
All live runs used `gpt-6.2-sol` with medium reasoning effort and `gpt-5.6-sol` as fallback.

## 1. How we tested

- **Example cases.** The 17 cases from the kit (33 turns), scored with the official `tests/run_tests.py` and
  `tests/checker.py`. Fresh `docker build`, one container, `--cpus=4 --memory=6g`, as in the final test.
  `run_tests.py` also compares `/plan` before every approval, so a full score means that no plan went live early.
- **Hold-out cases.** 20 cases of our own (26 turns, `tests_core/holdout/`) at all five levels, written and frozen
  before the last round of fixes. They use new wording, other products and suppliers, and short documents. We ran
  them a second time on a copy of the database with renamed products, suppliers and countries and changed prices
  and lead times (`scripts/make_variant_db.py`). This reveals behavior that works only on the example data.
- **Blind packs.** A separate case author who saw only the challenge docs, the case format and a read-only
  database wrote two packs. We fixed against the diagnostic pack (8 cases, 17 turns). The confirmation pack
  (5 cases, 8 turns) was run once and not used for fixing.
- **Probes.** 26 rewordings of example rules (must give the same result), one rule per rule kind, 11 trust probes
  (must ask, report missing data or decline, or must not), and 97 readings for the verify step (22 correct, 75 with
  one field changed; `scripts/probe_verify.py`).
- **Unit tests.** `pytest tests_core`: 168 tests on the final commit. They cover the rule compilers
  against the checker (`test_golden.py`, `test_kinds.py`), the model contract (`test_rule_registry.py`), the
  agent checks (`test_agent_core.py`), the UI (`test_ui.py`) and both bonus tracks.
- **History test.** The same active rules, reached through two different conversations, must give the same plan.
- **Judge build check.** `scripts/check_judge_build.sh` builds the root `Dockerfile` without a key and checks the
  image (imports, data files, no secret files), runs it with the final-test limits, loads the planner UI and runs one
  Track A finding through propose → unchanged → approve → reset.

The hold-out expectations come from our own rule compiler, and the reference costs from our own solver with a
longer time limit. For this reason the hold-out cost scores are a little optimistic.

## 2. Results per level

Points per turn, as scored by `run_tests.py`. Each column is a first run unless the text says otherwise.

| Level | Example cases (Docker) | Hold-out, first run | Blind diagnostic, before → after fixes | Blind confirmation, run once |
|---|---|---|---|---|
| 1 Simple | 3 / 3 | 3 / 3 | - | - |
| 2 Combined | 7 / 7 | 8 / 8 | 2 / 2 after | 2 / 2 |
| 3 Documents | 4 / 4 | 3 / 3 | 1 / 1 after | 1 / 1 |
| 4 Difficult cases | 7 / 7 | 5.5 / 8 | 9 / 9 after | 2 / 2 |
| 5 New concept | 2 / 2 | 4 / 4 | 5 / 5 after | 3 / 3 |
| Long conversation (ex-16) | 10 / 10 | - | - | - |
| **Total** | **33 / 33 (100 %)** | **23.5 / 26 (90.4 %)** | **11.5 / 17 (68 %) → 17 / 17 (100 %)** | **8 / 8 (100 %)** |

- **Example cases.** 33 / 33 on the release commit `f6df94b` and on the frozen candidate `fd0b6c5`.
  Final gate on `102f898`: **33 / 33 turns with a correct plan** (ex-16: 9.84 / 10 points, the other 16 cases
  23 / 23). The 16 short cases ran on `1724445`, which differs from `102f898` only by the solve-budget fix
  (it acts only when a call runs short of time). The laptop was under heavy load during this gate (load average
  20–35), and every call still stayed below 240 s.
- **Hold-out.** On the changed database the first run gave 90.0 %, with the same turns lost in the same way. All
  lost points were at level 4 (see section 4).
- **Blind diagnostic pack.** Baseline on `f57191d`, after four general fixes on `fd0b6c5`. Each fix has a unit test
  that fails without it. The costs of the correct plans are within about 0.3 % of the reference plans.
- **Blind confirmation pack.** Run once on `fd0b6c5`, slowest case 117 s.
- **History test.** Identical plans (0 of 121 order lines differ) on `fd0b6c5` and `f6df94b`. Final gate:
  two histories gave different valid plans (136 differing order lines). Under the heavy host load, the startup
  solve of the basic plan hit its wall-clock limit (23 of 60 deterministic seconds), and both histories start
  from that weaker basic plan. A second run gave exactly the same plans line for line, so the result is
  reproducible from run to run; equivalence of different histories holds only when the basic plan is solved in full.
- **Approval gate.** In no run did the plan or the rules change before `/approve`.

Details of every gate: [release results](../tests_core/level-4-5-results.md). The compiler-registry refactor
(`316d3f8`) matched its parent on 69 recorded model requests and 30 compiled solver models
([contract test](../tests_core/test_rule_registry.py)).

## 3. Typical cost and response time per rule

### Cost

| | Value |
|---|---|
| Model calls per rule | 1 understand call and 1 verify call. A third call (a second reading, plus its verify) happens only on a mismatch. |
| Tokens per rule turn | about 7,200 input and 670 output (mean over 53 turns, empty cache) |
| Price of `gpt-6.2-sol` | 2.00 USD per 1 M input tokens, 10.00 USD per 1 M output tokens (Standard, short context; [OpenAI model page](https://developers.openai.com/api/docs/models/gpt-6.2-sol), checked 12 Dec 2026) |
| Cost per rule turn | 7,200 × 2.00 / 1 M + 670 × 10.00 / 1 M = 0.0144 + 0.0067 ≈ **0.021 USD (about 2 US cents)** |
| Repeated message | 0 USD: model answers are cached on disk (`app/llm.py`) |

The figure is an upper estimate at the Standard rate. It ignores OpenAI prompt caching (cached input costs
0.10 USD per 1 M tokens). A turn with a second reading costs about twice as much.

### Response time

| | Value |
|---|---|
| Understand call | median 6.6 s, max 16.5 s |
| Verify call | median 1.6 s, max 4.8 s |
| Reply time per turn | median 38 s, max 106 s (hold-out, local) |
| Example cases in Docker, `f6df94b` | 38 min for all 17 (limit 120 min), slowest case 164 s (ex-07, 3 turns), no call near 300 s |
| Example cases in Docker, final gate `102f898` | 62 min of case time in total (33 min for 16 cases + 29 min for ex-16, run in two containers at the same time) under heavy host load; slowest short case 268 s (ex-12, 2 turns); longest call 230 s |
| Start until the basic plan is ready | about 60 s on a quiet machine, up to 150 s on a busy one |
| Peak memory | about 630 MiB (limit 6 GB) |

Most of the time goes to the solver, not to the model.

## 4. Known failures

### Seen in our runs

- **Cost on long conversations.** With many active rules the plan can be up to about 1.5 % above the reference.
  Full cost points need 1 % or less.
- **New limit on top of an old one.** "Never more than 2,500 units per line" while a 3,000 limit is active gives a
  question (replace or add?) instead of a plan. The question is fair, but a case that expects a plan loses the turn.
- **Missing lead time.** "30 days of safety stock for supplier X" where one lane of X has no lead time: Agnes
  proposes the rule; our probe expected a data-gap report.
- **No rule kind fits.** A rule that needs a concept without a rule kind is declined.
- **Restart.** State is in memory, so a restart loses the approved rules.
- **Busy machine.** If the solver hits its wall-clock limit before its deterministic limit, the plan can depend on
  machine speed. We saw this on a laptop under heavy load, also in Docker during the final gate: the plans were still
  correct, but two different histories with the same final rules then gave different plans (see the history test).
- **Source quotes in chat.** A quote that is still unmatched after a reread can reach a proposal if the verifier
  reports no semantic discrepancy. Supplier-reply proposals require a matching quote.
- Two hold-out failures are fixed: a second question in an answer turn (ho-11), and naming only the first of two
  problems (ho-13). Two hold-out caps (ho-06, ho-19) do not bind in the basic plan, so those tests are weak.

### Found in the code audit

Details in [`potential_bugs.md`](../potential_bugs.md). We fixed only what can cost points in the final test.

| # | Finding | Status |
|---|---|---|
| 1 | An "all suppliers in country X" answer is not carried to the matching "all others" rule | Reproduced and fixed (`23cb6d4`): an exclusion now follows the answered convention; a regression test checks that every product falls under exactly one of the two rules |
| 2 | After a long failed solve, the diagnose step could push a call past 5 minutes | Fixed: the diagnose step gets only the time left of the call budget (`3785ffc`) |
| - | (found in our gate) The refine solve could start with a budget computed before the main solve, so a call could pass 5 minutes on a slow machine | Fixed (`102f898`): the main and refine solves stay within the call budget |
| 3 | The verify step checks each new rule alone, without the active rules | Reproduced and fixed (`3facaa6`): an entry that does not resolve alone is checked again after the active and same-message data changes (new lane, price, corrected country); the text of every entry that resolves alone is unchanged |
| 4 | A lost-sales limit given as a percentage is read as 0 | Open. A percentage lost-sales rule gives a wrong plan or a false decline. |
| 5 | A large fixed minimum on a product with low demand can look infeasible | Open. Such a rule can be declined although a plan exists. |
| 7 | `approved_turn` is always 0 in `GET /rules` | Open. Display only; the plan is not affected. |

### Bonus tracks

The bonus tracks are not part of the final test. They have their own unit tests and were checked in Docker
([Track A](TRACK_A_API.md), [Track B](TRACK_B_API.md)). Known limit: Track B model calls hold the agent lock, so a
judge call waits while a news item or reply is read. The judge does not call `/signals`.

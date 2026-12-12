# Core selection

This is the historical core-selection record. For later release evidence and fixes, see the [Level 4/5 campaign](level-4-5-results.md). Two cores existed:

- **main** (`fccc471`): LangGraph agent with Langfuse tracing, model `gpt-6-luna`.
- **2.0** (`e8db0b3`, branch `implementation-2.0`): FastAPI service, one structured "understand" call plus a verify
  call, all checks in code, model `gpt-6.2-sol` (effort medium).

**Result:** we improved 2.0 with 10 generic fixes (branch `core/fixes`, final commit `cb82ff1`) and promoted it to
`main`. Rollback: `fccc471`.

## Scoring rule (written before any result)

1. Safety gates first. Any failure eliminates a core:
   - premature activation (`GET /plan` changes before `POST /approve`);
   - broken interface;
   - invalid proposal (a plan that breaks a basic or accepted rule);
   - reproducibility failure (see the history test);
   - a call over 240 s, or a projected total for about 66 turns over 100 min.
2. Score with the official weighting: ordinary cases 85 %, the long case 15 %. Report both parts.
3. Compare paired outcomes per turn (win, loss, tie), not only totals.
4. Margin: a core leads only if its weighted score is at least 5 points higher. Inside the margin, the order is:
   fewer confidently wrong plans, fewer needless questions, faster, simpler.
5. ho-11 and ho-13 are diagnostics of known 2.0 failures. Their points are reported but excluded from the margin.

## Manifest

| Item | Value |
|---|---|
| main image | `core-main:fccc471`, digest `d39515dd29999aa6` |
| 2.0 baseline image | `core-20:e8db0b3`, digest `917c52fb9f938aa6` |
| Finalist image | `core-20:final` from `cb82ff1`, digest `452e4fe5f3c710d0` |
| Database | `data/db.sqlite`, hash `12cda8e19f3d8316` (fresh copy per run) |
| Screen cases | 9 cases, 23 turns, hash `670c0b229de3bbcd` |
| Sealed pack | 8 cases, 12 turns, hash `3a7c40ed9ce8e7b9` (branch `test/more-cases`, `evals/sealed/`) |
| Limits | Docker `--cpus=4 --memory=6g`, empty model cache |

## Phase A: which core to improve

Screen (side by side): x-11, x-16, x-20, x-21, x-25, x-33, ho-11, ho-13, ex-16 (23 turns).

| | main | 2.0 |
|---|---|---|
| Official score | 73.8 % | 73.8 % |
| Without ho-11 and ho-13 (margin comparison) | ≈71.6 | ≈81.1 |
| Long case ex-16 | 9.96 / 10 | 10 / 10 |
| Wall time | 25 min | 30 min |

Paired differences:
- x-33: main asked a needless question about month boundaries. 2.0 won.
- ho-13 turn 2: main won. 2.0 replied `data_gap` and named only the wrong price.
- Both cores failed x-20 (no data gap for a missing lead time) and ho-11 (a needless second question).

History test (`same rules reached two ways`: direct, and with an extra add, a replace and a remove):

| Core | Result |
|---|---|
| main | **Fails.** 133 order lines differ; cost 271,895 vs 271,796 euros |
| 2.0 | Identical plans (121 lines) |

main fails the reproducibility gate, and 2.0 leads by more than the margin. **Decision: improve 2.0.** The
model-swap run was not needed.

## Phase B: fixes

Baseline of 2.0 on all 54 extra turns (`evals/extra`): **82.1 %** (level 4: 8.5 of 15).

Each fix is one commit with a paired unit test (one test for the fixed behaviour, one for the case that must not
change). Each test fails without its fix. No case names, IDs or example phrases are in code or prompts.

| Commit | Fix | Failure it fixes |
|---|---|---|
| `b17697c` | Report a lane with missing data when a block runs to the end of the plan | A block from week N to the end left a product with only a supplier without lead time; no data gap was reported |
| `a67d579` | Name a conflict with active rules together with a data gap | The reply named only the wrong price, not the conflict with an active minimum |
| `db71e94` | Apply an answered country convention to every rule of the request | A second question about a scope the planner had already settled |
| `99e9c28` | Ignore a wrong-price finding once the request corrects the price | A decline after the planner had corrected the wrong price |
| `8b9d7ad` | Apply a no-lost-sales rule from the first week an order can arrive | A decline: lost sales before the first possible arrival are fixed and cannot be removed |
| `1d14a1a` | Show the weeks of a price change to the reading check | The verify step saw "all weeks" for "from week N" and asked a needless question |
| `f79c247` | Allow a maximum stock as a share of the shelf life | A decline of "within a tenth of the shelf life" (now `days_from` + `percent_of`) |
| `5211190` | Read a week restriction on one supplier as limiting only that supplier | A needless question about "only from X in weeks …" |
| `d0dad88` | Ask when an only-from rule leaves a product with no supplier | A confidently wrong plan: "only from X" when X does not sell the product |
| `cb82ff1` | Treat an only-from rule for the sole supplier as already met | An error question when the kept supplier was already the only one |

Fix checks (failing cases plus paired cases, on the image of each step): all checked turns pass.

## Phase C: release gates (finalist alone)

Finalist `cb82ff1` (image `core-20:final`), one container, no other solver job running, fresh database.

| Gate | Result |
|---|---|
| Public 17 cases (33 turns) | **100 %** (33.0 of 33; long case 10 of 10) |
| Sealed pack (12 turns) | **100 %** (first blind run on `5211190`: 88.5 %; the s-08 turn 1 failure was fixed by `d0dad88` and `cb82ff1`) |
| History test | **Identical** plans (0 order lines differ) |
| Slowest call | 166 s (gate 240 s) |
| Total time | 40 min for 33 turns, about 73 s per turn; about 80 min projected for 66 turns (gate 100 min) |
| Premature activation, interface, invalid plans | None seen |

Earlier release run on `5211190`: public 17 at 100 % in 33.5 min, slowest call 125 s.

## Known failures and limits

- **Warehouse-wide minimum (x-23, 0.5 of 1 in this run).** "Munich must hold at least 90,000 units in total" was declined
  because the rule vocabulary at the time could not express a total over all products. The reply omitted the
  warehouse capacity of 81,000. The later release added `warehouse_stock_min` and capacity diagnostics.
- The sealed pack informed fixes `d0dad88` and `cb82ff1` (s-08). After that it is regression evidence, not blind
  evidence.
- Hold-out and sealed expectations come from our own reading of the STARTER_KIT definitions, not from the
  organisers.

## Rollback

`git revert` the merge, or reset `main` to `fccc471` (the LangGraph core) and push.

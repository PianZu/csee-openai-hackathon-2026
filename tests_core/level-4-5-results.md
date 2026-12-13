# Level 4/5 campaign and release: results

This file records what the Level 4/5 campaign changed and the results of every gate before the push to main.
Plan: `level-4-5-campaign.md` and `ui-release-handoff.md`.

## Setup

| Item | Value |
|---|---|
| Base | `origin/main` f57191d |
| Candidate (fixes frozen) | fd0b6c5 |
| Tested release commit | f6df94b (fd0b6c5 + merge of `origin/main` f77ae1c, bonus track B) |
| Model | gpt-6.2-sol, effort medium, fallback gpt-5.6-sol |
| Limits for every run | `--cpus=4 --memory=6g`, one container, fresh database copy |
| Database sha256 | `12cda8e1…dc0ea3dae` |
| Checker / run_tests sha256 | `8df282af…55be20` / `90672021…d779fb` |

Two blind case packs were written by a separate case author that saw only the challenge docs, the case format
and a read-only database. The fixer never saw the confirmation pack before its single run.

## Score before and after the fixes

Diagnostic pack (8 cases, 17 turns), scored per turn:

| Run | L2 | L3 | L4 | L5 | Total |
|---|---|---|---|---|---|
| Baseline, f57191d | | | | | 11.5 / 17 (68 %) |
| After the fixes, fd0b6c5 | 2 / 2 | 1 / 1 | 9 / 9 | 5 / 5 | **17 / 17 (100 %)** |

Costs of the correct plans are within about 0.3 % of the reference plans.

## Fixes

Each fix is general (no case names or numbers in code or prompts) and has a unit test that fails without it.

| Commit | Fix | Failure it fixes |
|---|---|---|
| 456ca76 | Report wrong data on the other suppliers when a supplier cap leaves part of a product's need to them | A plan with lost sales, and no data gap for the other supplier's wrong price or missing lead time |
| a065f86 | New kind `warehouse_stock_min`: a total stock floor per warehouse, checked by the engine; declined above capacity or before the first possible arrival | A warehouse-wide minimum could not be expressed |
| 1e71df8 | A data fact can correct a product's shelf life; the correction applies before the rules that read it | A rule based on shelf life used the wrong value (0) |
| fd0b6c5 | Ask, and name product, warehouse and weeks, when an order stop makes an active stock floor unreachable | A plan that broke an active floor, or a question that did not name the cause |

UI hardening (52d5bc3, 5244d50, 56449b6): attachments served as `text/plain` (`application/pdf` for PDF) with
`nosniff`; `POST /ui/approve` and `/ui/discard` need the current `run_id` and return 409 when the proposal
changed. The judge `/approve` is unchanged. `scripts/check_judge_build.sh` checks the judge build end to end.

## Confirmation pack (blind, run once)

5 cases, 8 turns, on fd0b6c5. Not used for fixing.

| L2 | L3 | L4 | L5 | Total | Slowest case |
|---|---|---|---|---|---|
| 2 / 2 | 1 / 1 | 2 / 2 | 3 / 3 | **8 / 8 (100 %)** | 117 s |

## Ship test

Fresh `docker build --no-cache`, one container, no other solver load.

| Gate | fd0b6c5 | f6df94b (after the track B merge) |
|---|---|---|
| Public 17 cases (33 turns) | **33 / 33**: L1 3/3, L2 7/7, L3 4/4, L4 7/7, L5 2/2, long 10/10 | **33 / 33**: L1 3/3, L2 7/7, L3 4/4, L4 7/7, L5 2/2, long 10/10 |
| Total time, public cases | 34 min (limit 120 min) | 38 min (about 20 % slower API replies) |
| Slowest case | 123 s (ex-07, 3 turns); every call under 240 s | 164 s (ex-07, 3 turns); slowest one-turn case 141 s; long case 102 s per turn on average; no call reached the 300 s runner timeout |
| History test (same rules reached two ways) | Identical plans, 0 lines differ | Identical plans, 0 lines differ |
| Browser checks (chat, document, discovery, stale tab 409, reset) | 19 / 19 | 19 / 19 (see note) |
| `scripts/check_judge_build.sh` | All checks pass | All checks pass |
| pytest `tests_core` | 103 passed | 143 passed |
| Plan or rules changed before approve | Never | Never |

`run_tests.py` compares `/plan` before every approve, so a full score also means no change went live early.
The report does not store per-call times; on fd0b6c5 the container log showed the long-case turns at 110 to
123 s.

Note on the browser checks on f6df94b: the full run passed 12 checks, then the stale-tab step got a question
instead of a proposal. The harness sends "never more than 2,500 units per line" while a 3,000 limit is active,
and Agnes asked whether the new limit replaces the old one. This is a fair question, not a UI fault. The
stale-tab part alone (`--stale-only`) then passed 7 / 7 on the same container.

## Track B handling

Bonus track B (`feat/track-b-external-signal`) landed on main as f77ae1c during the ship test. It was merged
into `l45/core` (no rebase, no force-push). Only `tests_core/test_ui.py` conflicted: both sides added it, and
the merge keeps both sets of tests. The changes to `app/agent.py`, `app/main.py` and `app/ui.py` are additive
(new news and supplier-reply endpoints, an explanation for unchanged orders) and do not touch the six judge
calls, the rule compiler or the planner. Because judge-path files changed, the ship test ran again on the
merged commit. The confirmation pack was not run again: its blind result belongs to fd0b6c5.

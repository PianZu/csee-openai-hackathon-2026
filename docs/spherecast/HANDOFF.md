# Spherecast demo handoff

The submission image starts Agnes 2.0 with `python -m app.main`. Open the planner UI at `/`. The production defaults are GPT-6.2 Sol with medium reasoning effort and four solver workers.

## Evidence for the presentation

- The latest recorded live release run, on `f6df94b`, scored **33/33 bundled turns** under the final-test Docker limits. The Level 4/5 confirmation pack scored **8/8** on `fd0b6c5`. The older holdout first run scored **90.4%** on the original data and **90.0%** on changed data. [Release results](../../tests_core/level-4-5-results.md) · [Holdout evaluation](../EVALUATION.md)
- The compiler-registry refactor in `316d3f8` passed **144 tests** and the key-free Docker judge check. Its offline comparison matched the model requests and compiled solver models from the upstream baseline. [Compatibility test](../../tests_core/test_rule_registry.py)

## Recorded demo runs

On commit `f57191d`, a freshly built image ran with 4 CPUs, 6 GB RAM, a fresh SQLite copy, and live GPT-6.2 Sol. Health was ready after **75.5 s**. Chromium rendered the chat and opened the planner-log panel with the Mekoralis finding.

- **Chat and approval:** The 30-day drinks rule from `ex-01` produced a proposal in **60.2 s**. The plan and rules stayed unchanged until approval. The official checker awarded **1/1** to the approved plan.
- **Bonus and approval:** The planner log showed four findings. The Mekoralis proposal took **153.6 s**. The finding became active only after approval, and all **14** Mekoralis order lines were multiples of 500. For a short presentation, stage this proposal before showing the approval step.
- **Key-free judge build on `316d3f8`:** Health was ready after **99 s**. The Mekoralis proposal took **50 s**. The check verified that approval made the rule active, that all **19** Mekoralis order lines were multiples of 500, and that reset restored the basic plan.

## Start from a fresh checkout

```bash
docker build -t agnes-demo .
docker run --rm -p 127.0.0.1:8000:8000 --cpus=4 --memory=6g -e OPENAI_API_KEY agnes-demo
```

Export `OPENAI_API_KEY` before starting the container. Open `http://localhost:8000` once `GET /health` returns 200. The official example runner is `python tests/run_tests.py --url http://localhost:8000`.

Run `scripts/check_judge_build.sh` for a key-free smoke test of the image, UI and Track A approval.

## Demo flow

1. **Propose a stock rule.** Enter “Keep 30 days of safety stock for all drinks.” Review the interpreted scope and the effect on costs and orders. Show the current plan, then approve and show the active rule and updated plan.
2. **Show a meaningful clarification.** Reset the conversation and use the first message from `ex-11`. Show the country data gap and that the plan stays unchanged. Supply the case’s clarification about Mekoralis Trading and suppliers in Thailand. If asked about Siamelle Naturals, give the case’s country confirmation before approving.
3. **Show Bonus Track A.** In a fresh conversation, open the planner-log panel. Show the evidence for Mekoralis’s 500-unit order multiple, propose it, then approve it. Show that the finding becomes active and the new Mekoralis order lines are multiples of 500. [Track A walkthrough](../TRACK_A_API.md)

The [example cases](../../examples/cases) contain the exact planner messages and follow-up answers. The [interface specification](../../INTERFACE.md) documents the approval workflow and scoring.

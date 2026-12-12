# Evals: our test cases as Langfuse datasets

Each case folder lives in the local Langfuse as its own dataset, one item per case, because rules stay active from turn to turn:

| Dataset | Cases | Folder |
|---|---|---|
| `agnes/example-cases` | the 17 example cases of the kit | `examples/cases/` |
| `agnes/extra-cases` | 33 own cases beyond the examples ([README](extra/README.md)) | `evals/extra/cases/` |
| `agnes/sealed-cases` | 8 blind cases, written before any output was seen | `evals/sealed/cases/` |
| `agnes/holdout-cases` | 20 frozen hold-out cases: final check only, never tune on them | `tests_core/holdout/cases/` |

- **Input:** the planner's side of each turn: `say`, attachments (base64), `answers_previous` and `if_question`.
- **Expected output:** `expect`, `mention`, `if_guessed` and `after_approval` (checks, data changes, reference cost).
- **Metadata:** level, title, turn count, attachments, expected reply types, source file.

An experiment plays each case with `run_case()` from `tests/run_tests.py`, so the points are the same as in the final test.

## Run

```bash
docker compose up -d                                   # agent on :8080, Langfuse on :3000
set -a; . observability/local-client.env; set +a

# `docker compose up` loads all datasets (service langfuse-seed). To reload by hand:
python evals/upload_example_cases.py                    # all
python evals/upload_example_cases.py --only extra       # example, extra, sealed, holdout
python evals/run_example_cases.py --run-name "my change"              # all cases, about 10 minutes
python evals/run_example_cases.py --only ex-01,ex-05 --run-name "..."  # some cases
python evals/run_example_cases.py --dataset agnes/extra-cases --run-name "..."
```

Compare runs at http://localhost:3000 → Datasets → `agnes/…-cases` → Experiments.

## Scores

| Score | Level | Meaning |
|---|---|---|
| `case_points` | case | Mean points per turn, from −0.5 to 1, as in the final test |
| `turns_passed` | case | Share of turns with more than 0 points |
| `cost_vs_reference` | case | Plan cost ÷ reference cost; 1.01 or less gives the full cost score |
| `case_error` | case | 1 when a call failed or broke the interface |
| `score` | run | Official total: the long case counts 15% |
| `main_score`, `long_score` | run | The two parts of `score` |

The cases run one after another (`max_concurrency=1`), because the service holds one conversation at a time. The service's own traces (`agnes-message`, `agnes-approve`) appear in the same Langfuse project, one session per case.

"""Run a case dataset (default `agnes/example-cases`) against a running service as a Langfuse experiment.

Each case is played exactly like the final test plays it: the task calls run_case() of tests/run_tests.py,
so replies, approvals, the checker and the points are the kit's own. Langfuse then shows per case:
  case_points            mean points per turn (-0.5 to 1), as in the final test
  turns_passed           share of turns with more than 0 points
  cost_vs_reference      plan cost / reference cost, over the turns that produced a scored plan
  case_error             1 when a call failed or broke the interface (the rest of the case got 0 points)
and for the whole run the official score (long case weighted 15%), the main score and the long-case score.

    docker compose up -d                                  # the service on :8080 and Langfuse on :3000
    set -a; . observability/local-client.env; set +a
    python evals/run_example_cases.py --run-name "baseline"            # all 17 cases
    python evals/run_example_cases.py --only ex-01,ex-02 --run-name "drinks-fix"
    python evals/run_example_cases.py --dataset agnes/extra-cases --run-name "baseline"
"""

import argparse
import base64
import json
import sys
import tempfile
import time
from pathlib import Path

from langfuse import get_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import checker  # noqa: E402
import run_tests  # noqa: E402

DATASET = "agnes/example-cases"


def _field(item, name: str):
    return item[name] if isinstance(item, dict) else getattr(item, name)


def case_from_item(item, documents: Path) -> dict:
    """Rebuild the case file from a dataset item and write its attachments to `documents`."""
    case_input, expected, metadata = _field(item, "input"), _field(item, "expected_output"), _field(item, "metadata")
    turns = []
    for turn_input, turn_expected in zip(case_input["turns"], expected["turns"]):
        for file in turn_input["files"]:
            (documents / file["name"]).write_bytes(base64.b64decode(file["content_base64"]))
        turn = {key: value for key, value in turn_input.items() if key != "files"}
        turn["files"] = [file["name"] for file in turn_input["files"]]
        turn.update(turn_expected)
        turns.append(turn)
    return {"id": case_input["case_id"], "title": case_input["title"], "level": metadata["level"], "turns": turns}


def make_task(url: str, data: dict, scoring: dict):
    client = run_tests.Client(url, scoring["timeout_seconds"])

    def task(*, item, **kwargs) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            case = case_from_item(item, Path(folder))
            started = time.monotonic()
            result = run_tests.run_case(client, data, case, Path(folder), scoring)
        result["seconds"] = round(time.monotonic() - started, 1)
        return result

    return task


# --- item evaluators -------------------------------------------------------------------------------------


def _outcomes(output: dict) -> str:
    return "\n".join(f"turn {n}: {turn['points']:+.2f} {turn['outcome']}" for n, turn in enumerate(output["turns"], 1))


def case_points(*, output, **kwargs):
    points = [turn["points"] for turn in output["turns"]]
    return {"name": "case_points", "value": sum(points) / len(points), "comment": _outcomes(output)}


def turns_passed(*, output, **kwargs):
    passed = sum(turn["points"] > 0 for turn in output["turns"])
    return {"name": "turns_passed", "value": passed / len(output["turns"]),
            "comment": f"{passed} of {len(output['turns'])} turns got points"}


def cost_vs_reference(*, output, **kwargs):
    ratios = [turn["details"]["cost"] / turn["details"]["reference_cost"]
              for turn in output["turns"] if turn.get("details", {}).get("reference_cost")]
    if not ratios:
        return []
    return {"name": "cost_vs_reference", "value": sum(ratios) / len(ratios),
            "comment": ", ".join(f"{ratio:.4f}" for ratio in ratios) + " (1.01 or less gives the full cost score)"}


def case_error(*, output, **kwargs):
    error = output.get("error")
    return {"name": "case_error", "value": 1.0 if error else 0.0, "comment": error or "no failed call"}


# --- run evaluators --------------------------------------------------------------------------------------


def make_run_evaluator(scoring: dict):
    def official_score(*, item_results, **kwargs):
        results = [result.output for result in item_results if isinstance(result.output, dict)]
        summary = run_tests.summarize(results, scoring)
        levels = ", ".join(f"level {name}: {level['points']:.2f}/{level['turns']}"
                           for name, level in sorted(summary["levels"].items()))
        evaluations = [
            {"name": "score", "value": summary["score"], "comment": levels},
            {"name": "main_score", "value": summary["main_score"], "comment": "all cases except the long one"},
        ]
        if "long_score" in summary:
            evaluations.append({"name": "long_score", "value": summary["long_score"], "comment": "the 10-turn case"})
        return evaluations

    return official_score


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8080", help="where the service listens")
    parser.add_argument("--dataset", default=DATASET, help="agnes/example-cases, agnes/extra-cases, "
                        "agnes/sealed-cases or agnes/holdout-cases (see evals/upload_example_cases.py)")
    parser.add_argument("--only", default="", help="comma-separated case ids, for example ex-01,ex-04")
    parser.add_argument("--run-name", default=None, help="name of the experiment run in Langfuse")
    parser.add_argument("--db", default=str(ROOT / "data" / "db.sqlite"), help="original dataset for the checker")
    args = parser.parse_args()

    scoring = json.loads((ROOT / "tests" / "scoring.json").read_text())
    data = checker.load_data(args.db)
    langfuse = get_client()
    items = langfuse.get_dataset(args.dataset).items
    only = {case_id.strip() for case_id in args.only.split(",") if case_id.strip()}
    if only:
        items = [item for item in items if item.metadata["case_id"] in only]
    # The kit's running order: the long case first, then one case of each level per round.
    order = {case["id"]: n for n, case in enumerate(run_tests.running_order(
        [{"id": item.metadata["case_id"], "level": item.metadata["level"]} for item in items]))}
    items.sort(key=lambda item: order[item.metadata["case_id"]])
    print(f"Running {len(items)} cases against {args.url} ...", flush=True)

    result = langfuse.run_experiment(
        name=args.dataset.replace("/", " ").replace("-", " "),
        run_name=args.run_name,
        description=f"{len(items)} cases of {args.dataset}, scored like tests/run_tests.py",
        data=items,
        task=make_task(args.url, data, scoring),
        evaluators=[case_points, turns_passed, cost_vs_reference, case_error],
        run_evaluators=[make_run_evaluator(scoring)],
        max_concurrency=1,  # the service holds one conversation at a time
        metadata={"service_url": args.url, "dataset": args.dataset},
    )
    langfuse.flush()
    for item_result in result.item_results:
        output = item_result.output or {}
        print(f"{output.get('id')}  level {output.get('level')}  ({output.get('seconds')} s)")
        if output.get("turns"):
            print("   " + _outcomes(output).replace("\n", "\n   "))
    for evaluation in result.run_evaluations:
        print(f"{evaluation.name}: {evaluation.value}  {evaluation.comment or ''}")
    print(f"Experiment: {result.experiment_url}")


if __name__ == "__main__":
    main()

"""Upload our test cases to Langfuse, one dataset per case folder (see DATASETS below).

  agnes/example-cases   the 17 example cases of the kit             examples/cases
  agnes/extra-cases     33 own cases beyond the examples            evals/extra/cases
  agnes/sealed-cases    8 blind cases, written before any output    evals/sealed/cases
  agnes/holdout-cases   20 frozen hold-out cases (final check only) tests_core/holdout/cases

One dataset item per case (a whole conversation), because the turns of a case depend on each other:
rules stay active from turn to turn. The expected results come from the case files themselves, so they
are ground truth, not AI-generated.

    set -a; . observability/local-client.env; set +a
    python evals/upload_example_cases.py                       # all datasets
    python evals/upload_example_cases.py --only extra,sealed   # some

Running it again updates the items in place (each item id is derived from the case id).
"""

import argparse
import base64
import json
import os
import time
import urllib.request
from pathlib import Path

from langfuse import get_client

ROOT = Path(__file__).resolve().parents[1]

# name -> (dataset, case folder, description). Attachments come from the `documents` folder next to `cases`.
DATASETS = {
    "example": ("agnes/example-cases", ROOT / "examples" / "cases",
                "The 17 example cases of the Spherecast starter kit."),
    "extra": ("agnes/extra-cases", ROOT / "evals" / "extra" / "cases",
              "33 own cases beyond the examples: other rules, documents and wordings (evals/extra/README.md)."),
    "sealed": ("agnes/sealed-cases", ROOT / "evals" / "sealed" / "cases",
               "8 blind cases, written before any candidate output was seen (evals/sealed)."),
    "holdout": ("agnes/holdout-cases", ROOT / "tests_core" / "holdout" / "cases",
                "20 frozen hold-out cases: run only as a final check, never tune prompts on their failures "
                "(tests_core/holdout/spec.py)."),
}

# The planner's side of a turn: what the test script sends. Everything else is the expected result.
INPUT_FIELDS = ("say", "answers_previous", "if_question")
EXPECTED_FIELDS = ("expect", "mention", "if_guessed", "after_approval")


def item_id(dataset: str, case_id: str) -> str:
    return f"{dataset.replace('/', '-')}-{case_id}"


def to_item(case: dict, documents: Path, dataset: str) -> dict:
    turns_input, turns_expected = [], []
    for turn in case["turns"]:
        files = [
            {"name": name, "content_base64": base64.b64encode((documents / name).read_bytes()).decode()}
            for name in turn["files"]
        ]
        turns_input.append({**{key: turn[key] for key in INPUT_FIELDS}, "files": files})
        # Only the keys the turn has: the test script treats a missing key differently from null.
        turns_expected.append({key: turn[key] for key in EXPECTED_FIELDS if key in turn})
    return {
        "id": item_id(dataset, case["id"]),
        "input": {"case_id": case["id"], "title": case["title"], "turns": turns_input},
        "expected_output": {"turns": turns_expected},
        "metadata": {
            "case_id": case["id"],
            "level": str(case["level"]),
            "title": case["title"],
            "core": case.get("core", False),
            "turn_count": len(case["turns"]),
            "has_files": any(turn["files"] for turn in case["turns"]),
            "expected_reply_types": sorted({kind for turn in case["turns"] for kind in turn["expect"]}),
            "source": str((documents.parent / "cases" / f"{case['id']}.json").relative_to(ROOT)),
        },
    }


def wait_for_langfuse(seconds: float) -> None:
    """Wait until Langfuse answers its health check (docker compose starts it in parallel)."""
    url = os.environ.get("LANGFUSE_BASE_URL") or os.environ.get("LANGFUSE_HOST", "http://localhost:3000")
    deadline = time.monotonic() + seconds
    while True:
        try:
            with urllib.request.urlopen(f"{url}/api/public/health", timeout=5) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        if time.monotonic() > deadline:
            raise SystemExit(f"Langfuse at {url} did not become ready within {seconds:.0f} seconds.")
        time.sleep(3)


def upload(langfuse, dataset: str, cases_folder: Path, description: str) -> int:
    documents = cases_folder.parent / "documents"
    langfuse.create_dataset(
        name=dataset,
        description=f"{description} One item per conversation. "
                    f"Run with evals/run_example_cases.py --dataset {dataset}: it scores each case like tests/run_tests.py.",
        metadata={"source": str(cases_folder.relative_to(ROOT)), "scoring": "tests/scoring.json"},
    )
    cases = [json.loads(path.read_text()) for path in sorted(cases_folder.glob("*.json"))]
    for case in cases:
        langfuse.create_dataset_item(dataset_name=dataset, **to_item(case, documents, dataset))
        print(f"{dataset}  {case['id']}: {len(case['turns'])} turns, level {case['level']}")
    return len(cases)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", default="", help=f"comma-separated datasets out of {','.join(DATASETS)}; default all")
    parser.add_argument("--wait", type=float, default=0, help="seconds to wait for Langfuse to become ready")
    args = parser.parse_args()
    names = [name.strip() for name in args.only.split(",") if name.strip()] or list(DATASETS)
    unknown = set(names) - set(DATASETS)
    if unknown:
        raise SystemExit(f"Unknown datasets: {', '.join(sorted(unknown))}. Choose from {', '.join(DATASETS)}.")
    if args.wait:
        wait_for_langfuse(args.wait)

    langfuse = get_client()
    for name in names:
        dataset, cases_folder, description = DATASETS[name]
        if not cases_folder.is_dir():
            print(f"Skipped {dataset}: {cases_folder.relative_to(ROOT)} does not exist.")
            continue
        count = upload(langfuse, dataset, cases_folder, description)
        print(f"Uploaded {count} cases to the dataset {dataset}.")
    langfuse.flush()

if __name__ == "__main__":
    main()

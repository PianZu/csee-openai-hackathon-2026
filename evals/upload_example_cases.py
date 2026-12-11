"""Upload the example cases of the kit to Langfuse as the dataset `agnes/example-cases`.

One dataset item per case (a whole conversation), because the turns of a case depend on each other:
rules stay active from turn to turn. The expected results come from the case files themselves, so they
are ground truth, not AI-generated.

    set -a; . observability/local-client.env; set +a
    python evals/upload_example_cases.py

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
DATASET = "agnes/example-cases"

# The planner's side of a turn: what the test script sends. Everything else is the expected result.
INPUT_FIELDS = ("say", "answers_previous", "if_question")
EXPECTED_FIELDS = ("expect", "mention", "if_guessed", "after_approval")


def item_id(case_id: str) -> str:
    return f"agnes-example-cases-{case_id}"


def to_item(case: dict, documents: Path) -> dict:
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
        "id": item_id(case["id"]),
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
            "source": f"examples/cases/{case['id']}.json",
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", default=str(ROOT / "examples" / "cases"))
    parser.add_argument("--wait", type=float, default=0, help="seconds to wait for Langfuse to become ready")
    args = parser.parse_args()
    if args.wait:
        wait_for_langfuse(args.wait)
    cases_folder = Path(args.cases)
    documents = cases_folder.parent / "documents"

    langfuse = get_client()
    langfuse.create_dataset(
        name=DATASET,
        description="The 17 example cases of the Spherecast starter kit, one item per conversation. "
                    "Run with evals/run_example_cases.py: it scores each case like tests/run_tests.py.",
        metadata={"source": "examples/cases", "scoring": "tests/scoring.json"},
    )
    cases = [json.loads(path.read_text()) for path in sorted(cases_folder.glob("*.json"))]
    for case in cases:
        langfuse.create_dataset_item(dataset_name=DATASET, **to_item(case, documents))
        print(f"{case['id']}: {len(case['turns'])} turns, level {case['level']}")
    langfuse.flush()
    print(f"Uploaded {len(cases)} cases to the dataset {DATASET}.")


if __name__ == "__main__":
    main()

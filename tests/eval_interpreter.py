"""Run from the repository root with PYTHONPATH=. python3 tests/eval_interpreter.py."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "legacy"))  # the old interpreter lives in legacy/
from interpreter import DEFAULT_MODEL, interpret_message  # noqa: E402
from interpreter.attachments import extract_attachment  # noqa: E402

DB = ROOT / "data/db.sqlite"


def example(case, turn=0):
    return json.loads((ROOT / f"examples/cases/{case}.json").read_text())["turns"][turn]["say"]


def load_attachments(turn):
    directory = ROOT / "examples/documents"
    return [extract_attachment(name, (directory / name).read_bytes()) for name in turn["files"]]


def eval_all_examples(only: str, report: Path | None, cache_dir: Path | None = None) -> int:
    """Run the official stateful eval in an isolated service and database."""
    work = Path(tempfile.mkdtemp(prefix="spherecast-eval-"))
    db_copy = work / "db.sqlite"
    shutil.copyfile(DB, db_copy)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    report = report or work / "report.json"
    log = work / "service.log"
    env = {**os.environ, "PORT": str(port), "DB_PATH": str(db_copy)}
    command = [sys.executable, str(ROOT / "legacy/app_server.py")]
    if cache_dir is not None:
        command = [sys.executable, str(ROOT / "tests/eval_replay.py"), str(cache_dir)]
    with log.open("w", encoding="utf-8") as output:
        service = subprocess.Popen(
            command,
            cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT,
        )
        try:
            deadline = monotonic() + 300
            while monotonic() < deadline:
                if service.poll() is not None:
                    raise RuntimeError(f"The eval service exited. See {log}")
                try:
                    with urlopen(f"{url}/health", timeout=1):
                        break
                except (URLError, TimeoutError):
                    sleep(0.5)
            else:
                raise RuntimeError(f"The eval service did not become ready. See {log}")
            subprocess.run(
                [sys.executable, "-u", str(ROOT / "tests/run_tests.py"),
                 "--url", url, "--report", str(report), "--only", only,
                 "--max-minutes", "120"],
                cwd=ROOT, check=True,
            )
            result = json.loads(report.read_text())
            turns = [turn for case in result.get("cases", []) for turn in case["turns"]]
            correct = sum(turn["outcome"] in {"as expected", "plan correct"} for turn in turns)
            print(f"Rule and workflow correctness: {correct}/{len(turns)} turns")
            return int(not turns or correct != len(turns))
        finally:
            service.terminate()
            try:
                service.wait(timeout=5)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait()
            if cache_dir is not None:
                events = [
                    json.loads(line) for line in log.read_text().splitlines()
                    if line.startswith('{"event": "eval_solver_cache",')
                ]
                replayed = [event for event in events if event["hit"]]
                saved = sum(
                    event["original_elapsed_seconds"] - event["current_elapsed_seconds"]
                    for event in replayed
                )
                print(f"Solver replay: {len(replayed)} hits, {len(events) - len(replayed)} misses, "
                      f"{saved:.1f}s of solver time avoided")
            print(f"Service log: {log}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all-examples", action="store_true", help="Run the official end-to-end eval")
    parser.add_argument("--only", default="", help="Comma-separated case IDs for the end-to-end eval")
    parser.add_argument("--report", type=Path, help="Path for the end-to-end runner's report")
    parser.add_argument("--cache-dir", type=Path, help="Opt-in solver replay directory outside the repository")
    args = parser.parse_args()
    cache_dir = args.cache_dir.expanduser().resolve() if args.cache_dir else None
    if cache_dir is not None and cache_dir.is_relative_to(ROOT):
        parser.error("--cache-dir must be outside the repository so it cannot enter the Docker build context")
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Live eval requires OPENAI_API_KEY.")
    print(f"Model: {os.getenv('OPENAI_MODEL', DEFAULT_MODEL)}", flush=True)
    if args.all_examples:
        return eval_all_examples(args.only, args.report.resolve() if args.report else None, cache_dir)
    if args.only or args.report or cache_dir:
        parser.error("--only, --report and --cache-dir require --all-examples")
    cases = [
        ("ex-01", example("ex-01"), "proposal"),
        ("paraphrase", "Hold a safety buffer equal to thirty days of demand for beverages.", "proposal"),
        ("ex-02 supplier closure", example("ex-02"), "proposal"),
        ("ex-03 minimum units", example("ex-03"), "proposal"),
        ("ex-16 final turn", example("ex-16", -1), "proposal"),
        ("single warehouse", "Hamburg should hold thirty days of safety stock for drinks.", "proposal"),
        ("ambiguous target", "Keep enough safety stock for drinks.", "question"),
        ("ex-05 warehouse targets", example("ex-05"), "proposal"),
        ("ex-04 conditional schedule", example("ex-04"), "proposal"),
        ("ex-06 budget exclusion", example("ex-06"), "proposal"),
        ("ex-08 supplier email", example("ex-08"), "proposal"),
        ("ex-09 policy PDF", example("ex-09"), "proposal"),
        ("ex-10 meeting notes", example("ex-10"), "proposal"),
        ("ex-17 approved CSV", example("ex-17"), "proposal"),
        ("ex-11 supplier-country scope", example("ex-11"), "data_gap"),
        ("ex-14 supplier cap", example("ex-14"), "proposal"),
        ("ex-15 capacity override", example("ex-15"), "proposal"),
    ]
    failures = 0
    for name, text, expected in cases:
        start = monotonic()
        attachments = []
        if name.startswith(("ex-08", "ex-09", "ex-10", "ex-17")):
            case = name.split()[0]
            turn = json.loads((ROOT / f"examples/cases/{case}.json").read_text())["turns"][0]
            attachments = load_attachments(turn)
        result = interpret_message(text, DB, attachments=attachments)
        passed = result["type"] == expected
        if name in {"ex-03 minimum units", "ex-16 final turn"} and passed:
            product_id, warehouse_ids, units = (17, [1, 2], 500) if name.startswith("ex-03") else (8, [2], 300)
            constraints = result["change"]["rule"]["constraints"]
            passed = all(
                c["kind"] == "minimum_stock" and c["scope"]["product_ids"] == [product_id]
                and c["parameters"] == {"units": units} for c in constraints
            ) and {w for c in constraints for w in c["scope"]["warehouse_ids"]} == set(warehouse_ids)
        elif name.startswith("ex-02") and passed:
            passed = result["change"]["rule"]["constraints"] == [{
                "kind": "supplier_closure", "scope": {"supplier_ids": [5], "weeks": [4, 5, 6]},
                "parameters": {},
            }]
        elif name.startswith("ex-05") and passed:
            constraints = result["change"]["rule"]["constraints"]
            passed = len(constraints) == 2 and {
                (tuple(c["scope"]["warehouse_ids"]), c["parameters"]["days"],
                 tuple(c["scope"]["product_ids"])) for c in constraints
            } == {((1,), 25, (1, 2, 3, 4, 5, 6)), ((2,), 15, (1, 2, 3, 4, 5, 6))}
        elif name.startswith("ex-04") and passed:
            passed = result["change"]["rule"]["constraints"] == [{
                "kind": "order_restriction",
                "scope": {"supplier_ids": [2], "weeks": [2, 4, 6, 8, 10, 12]},
                "parameters": {"unless_start_stock_below_days": 10},
            }]
        elif name.startswith("ex-06") and passed:
            passed = result["change"]["rule"]["constraints"] == [{
                "kind": "aggregate_cap",
                "scope": {"weeks": [1, 2, 3, 4], "product_ids": [*range(1, 7), *range(13, 31)]},
                "parameters": {"measure": "spend", "limit": 90000},
            }]
        elif name.startswith("ex-08") and passed:
            passed = result["change"]["rule"]["constraints"] == [{
                "kind": "supplier_closure", "scope": {"supplier_ids": [2], "weeks": [4, 5]},
                "parameters": {},
            }]
        elif name.startswith("ex-09") and passed:
            constraints = result["change"]["rule"]["constraints"]
            passed = all(
                c["kind"] == "safety_stock"
                and c["scope"]["product_ids"] == list(range(13, 19))
                and c["parameters"] == {"days": 28}
                for c in constraints
            ) and {w for c in constraints for w in c["scope"]["warehouse_ids"]} == {1, 2}
        elif name.startswith("ex-10") and passed:
            passed = result["change"]["rule"]["constraints"] == [{
                "kind": "order_multiple", "scope": {"supplier_ids": [4]}, "parameters": {"units": 600},
            }]
        elif name.startswith("ex-17") and passed:
            constraints = result["change"]["rule"]["constraints"]
            passed = len(constraints) == 3 and all(c["kind"] == "minimum_stock" for c in constraints) and {
                (tuple(c["scope"]["product_ids"]), tuple(c["scope"]["warehouse_ids"]), c["parameters"]["units"])
                for c in constraints
            } == {((10,), (1,), 600), ((10,), (2,), 400), ((23,), (2,), 250)}
            semantic = result["change"]["rule"]["semantic_rule"]["constraints"]
            passed = passed and all(c.get("evidence") for c in semantic) and {
                evidence["locator"]["row"] for c in semantic for evidence in c["evidence"]
            } == {2, 3, 5}
        elif name.startswith("ex-11") and passed:
            passed = "Mekoralis" in result["text"]
        elif name.startswith("ex-14") and passed:
            passed = result["change"]["rule"]["constraints"] == [{
                "kind": "aggregate_cap",
                "scope": {"supplier_ids": [1], "product_ids": [1, 7, 14], "weeks": list(range(1, 14))},
                "parameters": {"measure": "quantity", "limit": 3000},
            }]
        elif name.startswith("ex-15") and passed:
            passed = result["change"]["rule"]["overrides"] == [{
                "kind": "warehouse_capacity", "warehouse_id": 1,
                "weeks": [7, 8, 9, 10], "capacity_units": 34400,
            }]
        elif expected == "proposal" and passed:
            passed = result["change"]["rule"]["constraints"] == [{
                "kind": "safety_stock",
                "scope": {"product_ids": [7, 8, 9, 10, 11, 12], "warehouse_ids": [1] if name == "single warehouse" else [1, 2]},
                "parameters": {"days": 30},
            }]
        if expected == "decline":
            passed = passed and not result["text"].startswith("OpenAI interpretation")
        failures += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}: {result['type']} ({monotonic() - start:.2f}s) {result['text']}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())

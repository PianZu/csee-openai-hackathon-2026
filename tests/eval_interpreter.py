"""Run from the repository root with PYTHONPATH=. python3 tests/eval_interpreter.py."""

import argparse
import json
import os
from pathlib import Path
from time import monotonic

from interpreter import DEFAULT_MODEL, interpret_message
from interpreter.attachments import extract_attachment

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data/db.sqlite"


def example(case, turn=0):
    return json.loads((ROOT / f"examples/cases/{case}.json").read_text())["turns"][turn]["say"]


def load_attachments(turn):
    directory = ROOT / "examples/documents"
    return [extract_attachment(name, (directory / name).read_bytes()) for name in turn["files"]]


def eval_all_examples():
    """Compare interpreter outcomes with runner expectations, without simulating approvals."""
    expected_edits = {
        ("ex-07", 2): "replace",
        ("ex-07", 3): "remove",
        ("ex-16", 5): "replace",
        ("ex-16", 9): "remove",
    }
    total = matches = attachment_turns = 0
    for path in sorted((ROOT / "examples/cases").glob("ex-*.json")):
        for index, turn in enumerate(json.loads(path.read_text())["turns"], 1):
            total += 1
            expected = turn["expect"]
            attachments = load_attachments(turn)
            result = interpret_message(turn["say"], DB, attachments=attachments)
            matches_expected = result["type"] in expected and not result["text"].startswith("OpenAI interpretation")
            change = result.get("change") or {}
            expected_op = expected_edits.get((path.stem, index), "add")
            if result["type"] == "proposal":
                matches_expected = matches_expected and change.get("op") == expected_op
            if len(attachments) != len(turn["files"]):
                attachment_turns += 1
                matches_expected = False
            matches += matches_expected
            status = "MATCH" if matches_expected else "GAP"
            attachment_note = " (attachments omitted)" if len(attachments) != len(turn["files"]) else ""
            print(f"{status} {path.stem}/{index}: {result['type']} expected {expected}, operation {expected_op} for proposals{attachment_note}")
            print(json.dumps(change, ensure_ascii=False) if change else result["text"])
    print(f"{matches}/{total} outcomes matched ({attachment_turns} attachment turns without file content).")
    return int(matches != total)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all-examples", action="store_true", help="Probe every example turn independently")
    args = parser.parse_args()
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Live eval requires OPENAI_API_KEY.")
    print(f"Model: {os.getenv('OPENAI_MODEL', DEFAULT_MODEL)}")
    if args.all_examples:
        return eval_all_examples()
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
        ("ex-14 supplier cap", example("ex-14"), "decline"),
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

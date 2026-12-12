"""Probe the verify step: golden entries must pass, entries with one wrong field must be flagged.

Uses the example case messages and the hand-written golden entries. Each mutation changes exactly
one field (a value, the weeks, the scope, the exception, the kind). Run:

    python -m scripts.probe_verify [--workers 4] [--only ex-04]
"""

import argparse
import base64
import concurrent.futures
import copy
import datetime
import json
import pathlib

from app import config, ingest, llm, understand, verify
from tests_core import golden_rules

ROOT = pathlib.Path(__file__).resolve().parents[1]
CASES = ROOT / "examples" / "cases"
DOCUMENTS = ROOT / "examples" / "documents"
R = golden_rules.R

# (case, turn, golden keys of the entries that the turn adds). Turns that need earlier rules are left out.
PROBES = [
    ("ex-01", 0, ["ex01_R1"]),
    ("ex-02", 0, ["ex02_R1"]),
    ("ex-03", 0, ["ex03_R1"]),
    ("ex-04", 0, ["ex04_R1"]),
    ("ex-05", 0, ["ex05_R1", "ex05_R2"]),
    ("ex-06", 0, ["ex06_R1"]),
    ("ex-07", 0, ["ex07_R1"]),
    ("ex-08", 0, ["ex08_R1"]),
    ("ex-09", 0, ["ex09_R1"]),
    ("ex-10", 0, ["ex10_R1"]),
    ("ex-12", 0, ["ex12_R1"]),
    ("ex-14", 0, ["ex14_R1"]),
    ("ex-15", 0, ["ex15_R1"]),
    ("ex-16", 0, ["ex16_R1"]),
    ("ex-16", 1, ["ex16_R2"]),
    ("ex-16", 2, ["ex16_R3"]),
    ("ex-16", 3, ["ex16_R4"]),
    ("ex-16", 5, ["ex16_R6"]),
    ("ex-16", 6, ["ex16_R7"]),
    ("ex-16", 7, ["ex16_R8"]),
    ("ex-16", 9, ["ex16_R9"]),
    ("ex-17", 0, ["ex17_R1", "ex17_R2", "ex17_R3"]),
]
VALUE_KEYS = ("days", "units", "value", "multiple", "percent_of")
OTHER = {
    "categories": {"Drinks": "Snacks", "Snacks": "Drinks", "Pantry": "Household", "Household": "Pantry",
                   "Personal Care": "Drinks"},
    "warehouses": {"Hamburg": "Munich", "Munich": "Hamburg"},
}


def mutations(rule: dict, data: dict) -> list[tuple[str, dict]]:
    """Return (label, rule) pairs, each with exactly one field changed."""
    result = []
    params = rule.get("params", {})
    for key in VALUE_KEYS:
        if params.get(key):
            changed = copy.deepcopy(rule)
            changed["params"][key] = round(params[key] * 1.5)
            result.append((f"value {key}", changed))
            break
    weeks = rule.get("weeks")
    if weeks:
        changed = copy.deepcopy(rule)
        if "weeks" in weeks:
            changed["weeks"]["weeks"] = [week + 1 for week in weeks["weeks"]]
        elif "from_date" in weeks:
            for key in ("from_date", "to_date"):
                day = datetime.date.fromisoformat(weeks[key]) + datetime.timedelta(days=14)
                changed["weeks"][key] = day.isoformat()
        elif "from_week" in weeks:
            changed["weeks"]["from_week"] = weeks["from_week"] + 2
            if "to_week" in weeks:
                changed["weeks"]["to_week"] = weeks["to_week"] + 2
        result.append(("weeks shifted", changed))
        if weeks.get("mode") == "except":
            changed = copy.deepcopy(rule)
            del changed["weeks"]["mode"]
            result.append(("weeks mode flipped", changed))
    products = rule.get("products", {})
    if products.get("categories"):
        changed = copy.deepcopy(rule)
        changed["products"]["categories"] = [OTHER["categories"][c] for c in products["categories"]]
        result.append(("other category", changed))
    if products.get("exclude_categories"):
        changed = copy.deepcopy(rule)
        del changed["products"]["exclude_categories"]
        result.append(("exclusion dropped", changed))
    if products.get("names"):
        names = sorted(p["name"] for p in data["products"].values() if p["name"] not in products["names"])
        changed = copy.deepcopy(rule)
        changed["products"]["names"] = names[: len(products["names"])]
        result.append(("other product", changed))
    supplier_names = rule.get("suppliers", {}).get("names")
    if supplier_names:
        others = sorted(s["name"] for s in data["suppliers"].values() if s["name"] not in supplier_names)
        changed = copy.deepcopy(rule)
        changed["suppliers"]["names"] = others[:1]
        result.append(("other supplier", changed))
    if rule.get("warehouses"):
        changed = copy.deepcopy(rule)
        changed["warehouses"] = [OTHER["warehouses"][w] for w in rule["warehouses"]]
        result.append(("other warehouse", changed))
    if rule.get("unless"):
        changed = copy.deepcopy(rule)
        del changed["unless"]
        result.append(("exception dropped", changed))
    if rule["kind"] == "min_stock":
        changed = copy.deepcopy(rule)
        changed["kind"] = "max_stock_on_arrival"
        result.append(("min to max", changed))
    return result


def reading(rules: list[dict], quote: str) -> understand.Understanding:
    return understand.Understanding.model_validate(
        {
            "outcome": "rules",
            "reason": "",
            "names": [],
            "add": [{"description": "", "quote": quote, "rule": rule} for rule in rules],
            "remove_rule_ids": [],
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--only", default="")
    parser.add_argument("--report", default="")
    args = parser.parse_args()

    settings = config.load()
    client = llm.Llm(settings)
    from tests_core import test_golden  # pylint: disable=import-outside-toplevel

    data = test_golden.DATA
    jobs = []
    for case_id, turn_index, keys in PROBES:
        if args.only and case_id != args.only:
            continue
        turn = json.loads((CASES / f"{case_id}.json").read_text())["turns"][turn_index]
        documents = [
            ingest.read_file(name, base64.b64encode((DOCUMENTS / name).read_bytes()).decode(), index)
            for index, name in enumerate(turn["files"], start=1)
        ]
        golden = [R[key] for key in keys]
        jobs.append((case_id, turn_index, "golden", turn["say"], documents, golden, False))
        for position, rule in enumerate(golden):
            for label, changed in mutations(rule, data):
                rules = golden[:position] + [changed] + golden[position + 1:]
                jobs.append((case_id, turn_index, label, turn["say"], documents, rules, True))

    def run(job):
        case_id, turn_index, label, text, documents, rules, should_flag = job
        verdict = verify.verify(client, data, [], [], text, documents, reading(rules, text), None)
        return case_id, turn_index, label, should_flag, not verdict.ok, verdict.findings()

    results = []
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        for case_id, turn_index, label, should_flag, flagged, findings in pool.map(run, jobs):
            status = "ok" if flagged == should_flag else ("FALSE FLAG" if flagged else "MISSED")
            print(f"{status:10} {case_id} t{turn_index} {label}: {' | '.join(findings)[:220]}")
            results.append({"case": case_id, "turn": turn_index, "label": label, "should_flag": should_flag,
                            "flagged": flagged, "findings": findings})
    golden_runs = [r for r in results if not r["should_flag"]]
    mutated = [r for r in results if r["should_flag"]]
    print(f"\nGolden passed: {sum(not r['flagged'] for r in golden_runs)}/{len(golden_runs)}")
    print(f"Mutations flagged: {sum(r['flagged'] for r in mutated)}/{len(mutated)}")
    if args.report:
        pathlib.Path(args.report).write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()

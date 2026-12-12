"""Build the hold-out cases in the kit's case format from tests_core/holdout/spec.py.

    python -m scripts.build_holdout --db data/db.sqlite --out tests_core/holdout
    python -m scripts.build_holdout --db /tmp/variant/db.sqlite --rename /tmp/variant/rename.json --out /tmp/variant

The expected checks come from compiling the hand-written rule entries; the rule engine itself is verified
against the kit's checker by the golden tests. The reference cost is our own long solve, so it may be a
little above the true optimum. Writes <out>/cases/*.json and <out>/documents/*, and prints one line per turn.
"""

import argparse
import calendar
import datetime
import json
import pathlib
import re

from app import dataset
from app.planning import model as plan_model
from app.rules import engine, schema
from tests_core.holdout import spec

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCUMENTS = ROOT / "tests_core" / "holdout" / "documents"


def _substituter(rename: dict[str, str]):
    keys = sorted(rename, key=len, reverse=True)
    pattern = re.compile("|".join(re.escape(key) for key in keys)) if keys else None

    def apply(text: str) -> str:
        return pattern.sub(lambda match: rename[match.group(0)], text) if pattern else text

    return apply


def _month2(data: dict) -> tuple[str, list[int]]:
    """Name and weeks of the plan's second month (a week belongs to the month of its Monday)."""
    start = data["planning_start"]
    months: dict[tuple[int, int], list[int]] = {}
    for week in data["weeks"]:
        monday = start + datetime.timedelta(days=7 * (week - 1))
        months.setdefault((monday.year, monday.month), []).append(week)
    (_, month), weeks = list(months.items())[1]
    return calendar.month_name[month], weeks


def _rule(key: str, substitute, month2_weeks: list[int]) -> schema.Rule:
    text = substitute(json.dumps(spec.R[key])).replace('"{MONTH2_WEEKS}"', json.dumps(month2_weeks))
    return schema.Rule.model_validate(json.loads(text))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data" / "db.sqlite"))
    parser.add_argument("--out", default=str(ROOT / "tests_core" / "holdout"))
    parser.add_argument("--rename", help="JSON file {old text: new text} applied to all texts and rule entries")
    parser.add_argument("--time", type=float, default=90.0, help="deterministic solver time for the reference")
    parser.add_argument("--case", action="append")
    args = parser.parse_args()

    rename = json.loads(pathlib.Path(args.rename).read_text()) if args.rename else {}
    variant = bool(rename)
    substitute = _substituter(rename)
    data = dataset.load(args.db)
    month2_name, month2_weeks = _month2(data)
    out = pathlib.Path(args.out)
    (out / "cases").mkdir(parents=True, exist_ok=True)
    (out / "documents").mkdir(parents=True, exist_ok=True)
    if out.resolve() != DOCUMENTS.parent.resolve():
        for document in DOCUMENTS.iterdir():
            (out / "documents" / document.name).write_text(substitute(document.read_text()))

    settings = plan_model.SolverSettings(workers=4, deterministic_time=args.time, max_seconds=400.0)
    basic = engine.solve(engine.compile_rules(data, []), settings)
    print(json.dumps({"basic_cost": round(basic.check["cost"], 2)}), flush=True)

    def text(value: str) -> str:
        return substitute(value).replace("{MONTH2}", month2_name)

    for case in spec.CASES:
        if args.case and case["id"] not in args.case:
            continue
        if variant and case.get("variant", True) is False:
            continue
        names: dict[str, str] = {}
        active: list[str] = []
        approved = basic.result.orders
        turns = []
        for index, turn in enumerate(case["turns"]):
            row = {
                "say": text(turn["say"]),
                "files": turn["files"],
                "expect": turn["expect"],
                "mention": [[text(word) for word in group] for group in turn.get("mention", [])],
                "if_question": None,
                "answers_previous": turn.get("answers_previous", False),
            }
            log = {"case": case["id"], "turn": index, "expect": turn["expect"]}
            if "rules" in turn:
                for key in turn["rules"]:
                    names.setdefault(key, f"R{len(names) + 1}")
                entries = [(names[key], _rule(key, substitute, month2_weeks)) for key in turn["rules"]]
                program = engine.compile_rules(data, entries)
                issues = {rule_id: [i.message for i in program.issues(rule_id) if i.code != "note"] for rule_id, _ in entries}
                outcome = engine.solve(program, settings, basic.result.orders, refine_gap=0.0, refine_budget=400.0, approved=approved)
                if not outcome.ok:
                    raise SystemExit(f"{case['id']} turn {index}: no valid reference plan ({outcome.result.status})")
                new_rules = [names[key] for key in turn["rules"] if key not in active]
                row["after_approval"] = {
                    "new_rules": new_rules,
                    "reference_cost": round(outcome.check["cost"], 2),
                    "rules": [
                        {"rule": rule_id, "description": rule.description or rule.kind, "checks": program.compiled[rule_id].checks}
                        for rule_id, rule in entries
                        if program.compiled[rule_id].checks
                    ],
                    "data_changes": program.data_changes or {},
                }
                active = list(turn["rules"])
                approved = outcome.result.orders
                log.update(
                    cost=row["after_approval"]["reference_cost"],
                    s=outcome.result.seconds,
                    issues={k: v for k, v in issues.items() if v},
                )
            turns.append(row)
            print(json.dumps(log), flush=True)
        document = {"id": case["id"], "level": case["level"], "title": case["title"], "core": False, "turns": turns}
        (out / "cases" / f"{case['id']}.json").write_text(json.dumps(document, indent=1))


if __name__ == "__main__":
    main()

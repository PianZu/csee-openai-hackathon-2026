"""Golden rules: the expected rules of the example cases, written by hand in the model's spec format.

Each entry is compiled, solved and checked with the case's own checks (tests/checker.py), without the
model. It tests the general rule parts, the scope resolver, the data changes and the solver together, so a
failing case here is a rule-engine problem, and a failing case only with the model is an interpretation one.

    python evals/golden_rules.py                 # all (about 20 solves, ~15 minutes)
    python evals/golden_rules.py ex-04 ex-16     # some
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# legacy/ holds the old rule engine; it comes first so `rules` is not planner/rules.py.
sys.path[:0] = [str(ROOT / "legacy"), str(ROOT), str(ROOT / "planner"), str(ROOT / "tests")]
import checker  # noqa: E402
import planner  # noqa: E402
from rules import engine, feasibility, registry  # noqa: E402
from rules.compile import compile_rule  # noqa: E402

DAYS = lambda value, bound="min", position="end": {"position": position, "bound": bound, "unit": "days", "value": value}  # noqa: E731
UNITS = lambda value: {"position": "end", "bound": "min", "unit": "units", "value": value}  # noqa: E731
BLOCK = {"max_units": 0}


def rule(type_, description, params, products=None, suppliers=None, warehouses=None, weeks=None):
    return {"type": type_, "description": description, "source": "golden", "products": products,
            "suppliers": suppliers, "warehouses": warehouses, "weeks": weeks, "params": params}


SNACKS_25_HH = rule("stock_bound", "Snacks 25 days in Hamburg", DAYS(25), {"categories": ["Snacks"]}, warehouses=[1])
SNACKS_15_MU = rule("stock_bound", "Snacks 15 days in Munich", DAYS(15), {"categories": ["Snacks"]}, warehouses=[2])
RICE_CURRY = {"ids": [13, 15]}
X16 = {
    "R1": rule("stock_bound", "Jasmine Rice and Red Curry Paste 20 days", DAYS(20), RICE_CURRY),
    "R2": rule("line_limit", "No orders to Siamelle in weeks 3-5", BLOCK, suppliers={"ids": [4]}, weeks={"from_week": 3, "to_week": 5}),
    "R3": rule("line_limit", "Wiszelka lines multiple of 100", {"multiple": 100}, suppliers={"ids": [5]}),
    "R4": rule("total_limit", "Spend weeks 1-6 at most 110,000 without Personal Care",
               {"measure": "spend", "op": "<=", "value": 110000}, {"exclude_categories": ["Personal Care"]}, weeks={"from_week": 1, "to_week": 6}),
    "R5": rule("stock_bound", "Rice and Curry 30 days in Hamburg", DAYS(30), RICE_CURRY, warehouses=[1]),
    "R6": rule("line_limit", "Castorella only in weeks 1,3,5,7,9,11 unless below 5 days",
               {"max_units": 0, "unless_below_unit": "days", "unless_below_value": 5}, suppliers={"ids": [6]},
               weeks={"weeks": [1, 3, 5, 7, 9, 11], "complement": True}),
    "R7": rule("stock_bound", "Household at most 28 days on arrival", DAYS(28, "max", "start_on_arrival"), {"categories": ["Household"]}),
    "R8": rule("total_limit", "Lotavana at most 5,000 units of Pantry", {"measure": "quantity", "op": "<=", "value": 5000},
               {"categories": ["Pantry"]}, suppliers={"ids": [1]}),
    "R9": rule("stock_bound", "Ginger Shot 300 units in Munich", UNITS(300), {"ids": [8]}, warehouses=[2]),
}

# case id -> list of (turn number, specs active after that turn)
GOLDEN = {
    "ex-01": [(1, [rule("stock_bound", "Drinks 30 days", DAYS(30), {"categories": ["Drinks"]})])],
    "ex-02": [(1, [rule("line_limit", "No orders to Wiszelka in weeks 4-6", BLOCK, suppliers={"ids": [5]}, weeks={"weeks": [4, 5, 6]})])],
    "ex-03": [(1, [rule("stock_bound", "Olive Oil 500 units", UNITS(500), {"ids": [17]})])],
    "ex-04": [(1, [rule("line_limit", "Brenkhof only every second week from week 1, unless below 10 days",
                        {"max_units": 0, "unless_below_unit": "days", "unless_below_value": 10}, suppliers={"ids": [2]},
                        weeks={"every": 2, "start_week": 1, "complement": True})])],
    "ex-05": [(1, [SNACKS_25_HH, SNACKS_15_MU]),
              (2, [SNACKS_25_HH, SNACKS_15_MU, rule("stock_bound", "Snacks 35 days from week 8", DAYS(35), {"categories": ["Snacks"]}, weeks={"from_week": 8})])],
    "ex-06": [(1, [rule("total_limit", "Spend weeks 1-4 at most 90,000 without drinks", {"measure": "spend", "op": "<=", "value": 90000},
                        {"exclude_categories": ["Drinks"]}, weeks={"from_week": 1, "to_week": 4})])],
    "ex-07": [(1, [rule("line_limit", "No orders to Castorella in weeks 2-4", BLOCK, suppliers={"ids": [6]}, weeks={"from_week": 2, "to_week": 4})]),
              (2, [rule("line_limit", "No orders to Castorella in weeks 6-8", BLOCK, suppliers={"ids": [6]}, weeks={"from_week": 6, "to_week": 8})]),
              (3, [])],
    "ex-08": [(1, [rule("line_limit", "No orders to Brenkhof in weeks 4-5", BLOCK, suppliers={"ids": [2]}, weeks={"weeks": [4, 5]})])],
    "ex-09": [(1, [rule("stock_bound", "Pantry 28 days", DAYS(28), {"categories": ["Pantry"]})])],
    "ex-10": [(1, [rule("line_limit", "Siamelle lines multiple of 600", {"multiple": 600}, suppliers={"ids": [4]})])],
    "ex-11": [(2, [rule("data_change", "Mekoralis is in Vietnam", {"field": "supplier_country", "text": "Vietnam"}, suppliers={"ids": [3]}),
                   rule("data_change", "Siamelle is in Thailand", {"field": "supplier_country", "text": "Thailand"}, suppliers={"ids": [4]}),
                   rule("stock_bound", "Products with a supplier in Thailand 45 days", DAYS(45), {"supplier_countries": ["Thailand"], "country_match": "any"}),
                   rule("stock_bound", "All other products 20 days", DAYS(20), {"supplier_countries": ["Thailand"], "country_match": "none"})])],
    "ex-12": [(1, [rule("stock_bound", "Snacks 45 days", DAYS(45), {"categories": ["Snacks"]})]),
              (3, [rule("stock_bound", "Snacks 45 days", DAYS(45), {"categories": ["Snacks"]}),
                   rule("stock_bound", "Other categories at most 30 days on arrival", DAYS(30, "max", "start_on_arrival"), {"exclude_categories": ["Snacks"]})])],
    "ex-13": [(2, [rule("stock_bound", "Every product 25 days", DAYS(25))])],
    "ex-14": [(1, [rule("total_limit", "Lotavana at most 3,000 units of coconut products", {"measure": "quantity", "op": "<=", "value": 3000},
                        {"name_contains": ["coconut"]}, suppliers={"ids": [1]})])],
    "ex-15": [(1, [rule("data_change", "Hamburg at 40% capacity in weeks 7-10", {"field": "capacity", "mode": "percent_of", "value": 40},
                        warehouses=[1], weeks={"from_week": 7, "to_week": 10})])],
    "ex-16": [(4, [X16["R1"], X16["R2"], X16["R3"], X16["R4"]]),
              (10, [X16[r] for r in ("R3", "R4", "R5", "R6", "R7", "R8", "R9")])],
    "ex-17": [(1, [rule("stock_bound", "Oat Drink 600 in Hamburg", UNITS(600), {"ids": [10]}, warehouses=[1]),
                   rule("stock_bound", "Oat Drink 400 in Munich", UNITS(400), {"ids": [10]}, warehouses=[2]),
                   rule("stock_bound", "Toothpaste 250 in Munich", UNITS(250), {"ids": [23]}, warehouses=[2])])],
}

# Turns where the right answer is not a plan: the static checks must find the problem.
EXPECT_FINDINGS = {
    "ex-12": [rule("stock_bound", "Snacks 45 days", DAYS(45), {"categories": ["Snacks"]}),
              rule("stock_bound", "Every product at most 30 days on arrival", DAYS(30, "max", "start_on_arrival"))],
    "ex-13": [rule("stock_bound", "Every product 90 days", DAYS(90))],
}


def compile_all(specs: list[dict], data) -> list[dict]:
    """Compile in order; data changes apply before the next rule's scope is resolved."""
    rules = []
    for number, spec in enumerate(specs, 1):
        current = registry.apply_data_changes(data, rules)
        rules.append({"id": f"R{number}", **compile_rule(spec, current, "golden")})
    return rules


def main() -> None:
    only = set(sys.argv[1:])
    data = planner.load_data(str(ROOT / "data" / "db.sqlite"))
    check_data = checker.load_data(str(ROOT / "data" / "db.sqlite"))
    failures = 0
    for case_id, specs in EXPECT_FINDINGS.items():
        if only and case_id not in only:
            continue
        rules = compile_all(specs, data)
        findings = feasibility.check(rules, registry.apply_data_changes(data, rules))
        print(f"{case_id} static check: {'OK' if findings else 'MISSED'} - {findings[0].text if findings else ''}", flush=True)
        failures += not findings
    for case_id, states in GOLDEN.items():
        if only and case_id not in only:
            continue
        case = json.loads((ROOT / "examples" / "cases" / f"{case_id}.json").read_text())
        for turn_number, specs in states:
            expected = case["turns"][turn_number - 1]["after_approval"]
            rules = compile_all(specs, data)
            started = time.monotonic()
            result = engine.solve(data, rules)
            if result["status"] != "feasible":
                print(f"{case_id} t{turn_number}: NO PLAN ({result['status']})", flush=True)
                failures += 1
                continue
            report = checker.check_plan(check_data, result["orders"], expected["rules"], expected["data_changes"])
            broken = [name for name, r in report["rules"].items() if not r["obeyed"]]
            ratio = report["cost"] / expected["reference_cost"] - 1
            ok = report["valid"] and not broken
            failures += not ok
            print(f"{case_id} t{turn_number}: {'OK  ' if ok else 'FAIL'} cost {ratio:+.2%} vs reference "
                  f"({time.monotonic() - started:.0f}s){'' if report['valid'] else ' BASIC: ' + str(report['basic_violations'][:2])}"
                  f"{'' if not broken else ' BROKEN ' + str({b: report['rules'][b]['violations'][:2] for b in broken})}", flush=True)
    print(f"\n{failures} failures")


if __name__ == "__main__":
    main()

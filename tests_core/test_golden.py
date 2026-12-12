"""Golden tests: hand-written rules compile to exactly the checks of the example cases."""

import json
import pathlib

import pytest

from app import dataset
from app.rules import engine, schema
from tests_core import golden_rules

ROOT = pathlib.Path(__file__).resolve().parents[1]
CASES = {path.stem: json.loads(path.read_text()) for path in sorted((ROOT / "examples" / "cases").glob("*.json"))}
DATA = dataset.load(str(ROOT / "data" / "db.sqlite"))
FILTER_UNIVERSE = {
    "suppliers": sorted(DATA["suppliers"]),
    "products": sorted(DATA["products"]),
    "warehouses": sorted(DATA["warehouses"]),
    "weeks": list(DATA["weeks"]),
}


def normalize(check: dict) -> dict:
    """Make two equivalent checks compare equal (order of items, null filter = all)."""
    result = {}
    for key, value in check.items():
        if key == "items":
            result[key] = sorted(tuple(item) for item in value)
        elif key in FILTER_UNIVERSE:
            result[key] = None if value is None or sorted(value) == FILTER_UNIVERSE[key] else sorted(value)
        elif key == "unit_values":
            result[key] = {str(k): v for k, v in value.items()}
        else:
            result[key] = value
    for key in ("penalty",):
        result.setdefault(key, None)
    return result


def turn_cases():
    for case_id, turns in golden_rules.GOLDEN.items():
        for index, rules in enumerate(turns):
            if rules is not None:
                yield pytest.param(case_id, index, rules, id=f"{case_id}-T{index}")


def compile_turn(rules: dict[str, dict]) -> engine.Program:
    entries = [(name, schema.Rule.model_validate(rule)) for name, rule in rules.items()]
    return engine.compile_rules(DATA, entries)


@pytest.mark.parametrize(("case_id", "index", "rules"), list(turn_cases()))
def test_checks_match_case(case_id: str, index: int, rules: dict[str, dict]) -> None:
    expected = CASES[case_id]["turns"][index]["after_approval"]
    program = compile_turn(rules)
    for case_rule in expected["rules"]:
        produced = [normalize(check) for check in program.compiled[case_rule["rule"]].checks]
        wanted = [normalize(check) for check in case_rule["checks"]]
        assert produced == wanted, case_rule["rule"]
    assert (program.data_changes or {}) == (expected.get("data_changes") or {})


def test_checks_have_no_open_issues_for_clear_rules() -> None:
    program = compile_turn(golden_rules.GOLDEN["ex-01"][0])
    assert not program.issues("R1")


def test_thailand_rule_reports_missing_country_without_facts() -> None:
    program = compile_turn({"R1": golden_rules.R["ex11_R1"] | {"products": {"supplied_from_countries": ["Thailand"]}}})
    codes = {issue.code for issue in program.issues("R1")}
    assert {"missing_value", "ambiguous_scope", "note"} <= codes
    named = {name for issue in program.issues("R1") for name in issue.names}
    assert "Mekoralis Trading" in named and "TH" in named

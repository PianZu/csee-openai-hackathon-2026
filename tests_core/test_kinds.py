"""Tests for rule parts that the example cases do not use (no model calls, no long solves)."""

import pytest

from app import data_audit, dataset
from app.planning import model as plan_model
from app.rules import engine, resolve, schema
from tests_core import test_golden


def _checks(rule: dict) -> list[dict]:
    return test_golden.compile_turn({"R1": rule}).compiled["R1"].checks


def test_sum_limit_per_month_follows_the_month_of_each_monday() -> None:
    checks = _checks(
        {
            "kind": "sum_limit",
            "suppliers": {"names": ["Mekoralis Trading"]},
            "params": {"measure": "quantity", "op": "<=", "value": 5000, "each": ["month"]},
        }
    )
    assert [check["weeks"] for check in checks] == [[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12, 13]]
    assert all(check["value"] == 5000 and check["suppliers"] == [3] for check in checks)


def test_sum_limit_per_week_and_warehouse_gives_one_check_per_pair() -> None:
    checks = _checks(
        {
            "kind": "sum_limit",
            "suppliers": {"names": ["Brenkhof Produktion"]},
            "weeks": {"from_week": 2, "to_week": 4},
            "params": {"measure": "orders", "op": "<=", "value": 1, "each": ["week", "warehouse"]},
        }
    )
    assert sorted((check["weeks"][0], check["warehouses"][0]) for check in checks) == [
        (week, warehouse) for week in (2, 3, 4) for warehouse in (1, 2)
    ]


def test_per_supplier_groups_skip_suppliers_without_a_lane_for_the_products() -> None:
    checks = _checks(
        {
            "kind": "sum_limit",
            "products": {"names": ["Coconut Water 500 ml"]},
            "params": {"measure": "quantity", "op": ">=", "value": 100, "each": ["supplier"]},
        }
    )
    lane_suppliers = sorted(sid for sid, pid in test_golden.DATA["lanes"] if pid == 7)
    assert [check["suppliers"] for check in checks] == [[sid] for sid in lane_suppliers]


def test_a_rule_that_does_not_bind_keeps_the_hinted_plan() -> None:
    basic = engine.solve(test_golden.compile_turn({}), plan_model.SolverSettings(4, 1.0))
    program = test_golden.compile_turn({"R1": {"kind": "total_cost_max", "params": {"value": 10_000_000}}})
    outcome = engine.solve(program, plan_model.SolverSettings(4, 1.0), basic.result.orders)
    assert outcome.ok
    assert outcome.check["cost"] <= basic.check["cost"] + 1e-6
    assert dataset.checker.check_plan(test_golden.DATA, outcome.result.orders, [])["valid"]


def test_forcing_a_lane_with_a_wrong_price_reports_bad_value() -> None:
    findings = data_audit.audit_path(str(test_golden.ROOT / "data" / "db.sqlite"))
    rule = schema.Rule.model_validate(
        {
            "kind": "order_limit",
            "products": {"names": ["Surface Cleaner 750 ml"]},
            "suppliers": {"exclude_names": ["Castorella Alimentos"]},
            "params": {"max_units": 0},
        }
    )
    program = engine.compile_rules(test_golden.DATA, [("R1", rule)], findings)
    issues = program.issues("R1")
    assert [issue.code for issue in issues] == ["bad_value"]
    assert "Castorella Alimentos" in issues[0].message and "195" in issues[0].message


def test_a_corrected_price_in_the_same_request_clears_the_wrong_price() -> None:
    findings = data_audit.audit_path(str(test_golden.ROOT / "data" / "db.sqlite"))
    price = schema.Rule.model_validate(
        {
            "kind": "price_change",
            "products": {"names": ["Surface Cleaner 750 ml"]},
            "suppliers": {"names": ["Castorella Alimentos"]},
            "params": {"price": 1.95},
        }
    )
    block = schema.Rule.model_validate(
        {
            "kind": "order_limit",
            "products": {"names": ["Surface Cleaner 750 ml"]},
            "suppliers": {"exclude_names": ["Castorella Alimentos"]},
            "params": {"max_units": 0},
        }
    )
    program = engine.compile_rules(test_golden.DATA, [("R1", price), ("R2", block)], findings)
    assert program.issues("R1") == [] and program.issues("R2") == []


@pytest.mark.parametrize(("weeks", "reported"), [({"from_week": 3}, True), ({"weeks": [3, 4]}, False)])
def test_a_block_until_the_end_reports_a_remaining_lane_without_lead_time(weeks: dict, reported: bool) -> None:
    rule = schema.Rule.model_validate(
        {
            "kind": "order_limit",
            "products": {"names": ["Body Lotion 250 ml"]},
            "suppliers": {"names": ["Brenkhof Produktion"]},
            "weeks": weeks,
            "params": {"max_units": 0},
        }
    )
    issues = engine.compile_rules(test_golden.DATA, [("R1", rule)]).issues("R1")
    assert [issue.code for issue in issues] == (["missing_value"] if reported else [])
    if reported:
        assert "Wiszelka Partners" in issues[0].message and "lead time" in issues[0].message


@pytest.mark.parametrize(("cap", "reported"), [(2000, True), (10**7, False)])
def test_a_supplier_cap_below_the_need_reports_a_wrong_price_of_the_other_supplier(cap: int, reported: bool) -> None:
    findings = data_audit.audit_path(str(test_golden.ROOT / "data" / "db.sqlite"))
    rule = schema.Rule.model_validate(
        {
            "kind": "sum_limit",
            "products": {"names": ["Surface Cleaner 750 ml"]},
            "suppliers": {"names": ["Wiszelka Partners"]},
            "params": {"measure": "quantity", "op": "<=", "value": cap},
        }
    )
    issues = engine.compile_rules(test_golden.DATA, [("R1", rule)], findings).issues("R1")
    assert [issue.code for issue in issues] == (["bad_value"] if reported else [])
    if reported:
        assert "Castorella Alimentos" in issues[0].message and "195" in issues[0].message


def test_a_country_that_matches_only_through_a_missing_country_reports_the_gap() -> None:
    rule = schema.Rule.model_validate(
        {"kind": "order_limit", "suppliers": {"countries": ["Vietnam"]}, "weeks": {"to_week": 4}, "params": {"max_units": 0}}
    )
    with pytest.raises(engine.CompileError) as caught:
        engine.compile_rules(test_golden.DATA, [("R1", rule)])
    assert isinstance(caught.value.reason, resolve.ResolveError)
    assert [issue.code for issue in caught.value.reason.issues] == ["missing_value"]
    assert "Mekoralis Trading" in caught.value.reason.issues[0].message


def test_a_cheaper_approved_plan_that_obeys_all_rules_is_kept() -> None:
    good = engine.solve(test_golden.compile_turn({}), plan_model.SolverSettings(4, 5.0))
    rough = engine.solve(test_golden.compile_turn({}), plan_model.SolverSettings(4, 5.0, first_solution=True))
    assert good.check["cost"] < rough.check["cost"]
    program = test_golden.compile_turn({"R1": {"kind": "total_cost_max", "params": {"value": 10_000_000}}})
    settings = plan_model.SolverSettings(4, 5.0, first_solution=True)
    outcome = engine.solve(program, settings, rough.result.orders, approved=good.result.orders)
    assert outcome.ok and abs(outcome.check["cost"] - good.check["cost"]) < 1e-6


def test_no_lost_sales_applies_from_the_first_possible_arrival_and_can_be_planned() -> None:
    rule = {"kind": "lost_sales_max", "products": {"names": ["Hand Soap 300 ml", "Dish Soap 500 ml"]}, "params": {"value": 0}}
    program = test_golden.compile_turn({"R1": rule})
    checks = program.compiled["R1"].checks
    assert sorted(check["products"][0] for check in checks) == [22, 25]
    for check in checks:
        assert min(check["weeks"]) == dataset.first_arrival_week(test_golden.DATA, check["products"][0])
    assert engine.solve(program, plan_model.SolverSettings(4, 5.0)).ok


def test_a_positive_lost_sales_limit_stays_one_total() -> None:
    checks = _checks({"kind": "lost_sales_max", "products": {"categories": ["Drinks"]}, "params": {"value": 50}})
    assert len(checks) == 1 and checks[0]["value"] == 50 and checks[0]["weeks"] is None


def test_max_stock_from_a_share_of_the_shelf_life() -> None:
    data = test_golden.DATA
    product_id, product = next(
        (pid, prod) for pid, prod in sorted(data["products"].items()) if (prod["shelf_life_days"] or 0) >= 100
    )
    rule = {"kind": "max_stock_on_arrival", "products": {"names": [product["name"]]}, "params": {"days_from": "shelf_life"}}
    full = _checks(rule)[0]["items"][0]
    tenth = _checks({**rule, "params": {"days_from": "shelf_life", "percent_of": 10}})[0]["items"][0]
    warehouse_id = full[1]
    assert full[3] == dataset.units_for_days_max(data, product_id, warehouse_id, product["shelf_life_days"])
    assert tenth[3] == dataset.units_for_days_max(data, product_id, warehouse_id, product["shelf_life_days"] / 10)


def _issue_codes(rule: dict) -> list[str]:
    return [issue.code for issue in test_golden.compile_turn({"R1": rule}).compiled["R1"].issues]


def test_only_from_a_supplier_without_a_lane_reports_that_the_product_has_no_supply() -> None:
    data = test_golden.DATA
    product_id = min(data["products"])
    product = data["products"][product_id]["name"]
    sellers = {sid for sid, pid in data["lanes"] if pid == product_id}
    seller = data["suppliers"][min(sellers)]["name"]
    other = data["suppliers"][min(set(data["suppliers"]) - sellers)]["name"]
    rule = {"kind": "order_limit", "products": {"names": [product]}, "params": {"max_units": 0}}
    assert "no_supply" in _issue_codes({**rule, "suppliers": {"exclude_names": [other]}})
    assert "no_supply" not in _issue_codes({**rule, "suppliers": {"exclude_names": [seller]}})
    assert "no_supply" not in _issue_codes(rule)


def test_only_from_the_sole_supplier_is_a_note_not_an_error() -> None:
    data = test_golden.DATA
    product_id = next(
        pid for pid in sorted(data["products"]) if len({sid for sid, p in data["lanes"] if p == pid}) == 1
    )
    seller = data["suppliers"][next(sid for sid, p in data["lanes"] if p == product_id)]["name"]
    product = data["products"][product_id]["name"]
    rule = {"kind": "order_limit", "products": {"names": [product]}, "params": {"max_units": 0}}
    assert _issue_codes({**rule, "suppliers": {"exclude_names": [seller]}}) == ["note"]
    other = data["suppliers"][next(sid for sid in sorted(data["suppliers"]) if (sid, product_id) not in data["lanes"])]
    with pytest.raises(engine.CompileError):
        _issue_codes({**rule, "suppliers": {"names": [other["name"]]}})


def _warehouse_floor(units: int, weeks: dict) -> dict:
    return {"kind": "warehouse_stock_min", "warehouses": ["Munich"], "weeks": weeks, "params": {"units": units}}


def _munich_total(orders: list[dict], week: int) -> int:
    data = test_golden.DATA
    lines, _ = dataset.checker.read_orders(data, orders)
    end_stock = dataset.checker.simulate(data, lines)["end_stock"]
    munich = next(wid for wid, warehouse in data["warehouses"].items() if warehouse["name"] == "Munich")
    return sum(end_stock[product_id, munich, week] for product_id in data["products"])


def test_a_warehouse_floor_is_planned_and_verified_outside_the_checker() -> None:
    basic = engine.solve(test_golden.compile_turn({}), plan_model.SolverSettings(4, 1.0))
    last = test_golden.DATA["weeks"][-1]
    units = _munich_total(basic.result.orders, last) + 5000
    program = test_golden.compile_turn({"R1": _warehouse_floor(units, {"from_week": last})})
    assert program.checker_rules() == []
    assert not program.check_plan(basic.result.orders)["all_rules_obeyed"]
    outcome = engine.solve(program, plan_model.SolverSettings(4, 2.0), basic.result.orders)
    assert outcome.ok
    assert _munich_total(outcome.result.orders, last) >= units


def _shelf_life_floor() -> dict:
    return {
        "kind": "min_stock",
        "products": {"names": ["Kitchen Roll 4-pack"]},
        "params": {"days_from": "shelf_life", "percent_of": 1},
    }


def test_a_corrected_shelf_life_clears_the_wrong_value_for_rules_that_read_it() -> None:
    fact = {
        "kind": "data_fact",
        "products": {"names": ["Kitchen Roll 4-pack"]},
        "params": {"field": "shelf life", "new_value": "300 days"},
    }
    program = test_golden.compile_turn({"R1": fact, "R2": _shelf_life_floor()})
    assert program.issues("R1") == [] and program.issues("R2") == []
    assert program.compiled["R2"].checks[0]["items"]
    without = test_golden.compile_turn({"R2": _shelf_life_floor()})
    assert [issue.code for issue in without.issues("R2")] == ["bad_value"]


def test_a_shelf_life_fact_needs_a_positive_number_of_days() -> None:
    fact = {
        "kind": "data_fact",
        "products": {"names": ["Kitchen Roll 4-pack"]},
        "params": {"field": "shelf_life", "new_value": "soon"},
    }
    with pytest.raises(engine.CompileError):
        test_golden.compile_turn({"R1": fact})


class _FakeModel:
    """Stands in for the CP-SAT model: records each solve's wall-clock limit and lets fake time pass."""

    limits: list[float] = []
    clock = [0.0]

    def __init__(self, data: dict, parts: list) -> None:
        del data, parts

    def solve(self, settings: plan_model.SolverSettings, hint: list | None) -> plan_model.SolveResult:
        del hint
        _FakeModel.limits.append(settings.max_seconds)
        _FakeModel.clock[0] += 100.0
        return plan_model.SolveResult("FEASIBLE", [], 100.0, 50.0, 100.0)


@pytest.mark.parametrize(("deadline", "limits"), [(None, [150.0, 150.0]), (130.0, [150.0, 30.0]), (100.5, [150.0])])
def test_refine_solve_ends_by_the_deadline_left_after_the_first_solve(monkeypatch, deadline, limits) -> None:
    _FakeModel.limits = []
    _FakeModel.clock = [0.0]
    monkeypatch.setattr(engine.plan_model, "PlanModel", _FakeModel)
    monkeypatch.setattr(engine.time, "perf_counter", lambda: _FakeModel.clock[0])
    program = test_golden.compile_turn({})
    settings = plan_model.SolverSettings(4, 1.0, max_seconds=150.0)
    engine.solve(program, settings, refine_gap=0.01, refine_budget=150.0, refine_deadline=deadline)
    assert _FakeModel.limits == limits

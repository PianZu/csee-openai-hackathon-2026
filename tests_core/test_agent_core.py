"""Tests for file ingest and the deterministic prechecks of the agent (no model calls)."""

import base64
import dataclasses
import pathlib
import types

import pytest

from app import agent, config, dataset, ingest, understand, verify
from app.rules import engine, schema
from tests_core import golden_rules, test_golden

DOCUMENTS = pathlib.Path(__file__).resolve().parents[1] / "examples" / "documents"


def _read(name: str) -> ingest.Document:
    raw = (DOCUMENTS / name).read_bytes()
    return ingest.read_file(name, base64.b64encode(raw).decode(), 1)


def _text(document: ingest.Document) -> str:
    return "\n".join(segment.text for segment in document.segments)


def test_eml_is_decoded_and_keeps_the_binding_sentence() -> None:
    text = _text(_read("brenkhof_thread.eml"))
    assert "closed for maintenance from Monday 25 January to Sunday 7 February 2027" in text
    assert "=20" not in text and "=\n" not in text


def test_csv_rows_keep_their_status() -> None:
    rows = [segment.text for segment in _read("minimum_stock_list.csv").segments]
    assert any("Status=draft" in row and "Shampoo" in row for row in rows)
    assert sum("Status=approved" in row for row in rows) == 3


def test_pdf_and_txt_have_numbered_segments() -> None:
    for name in ("purchasing_policy_2027.pdf", "operations_meeting_notes.txt"):
        document = _read(name)
        assert len(document.segments) > 1
        assert document.segments[0].id == "F1.1"


def test_quote_matching_ignores_case_and_spacing() -> None:
    assert ingest.quote_found("closed  for maintenance", ["Our plant is Closed for\nmaintenance."])
    assert not ingest.quote_found("closed for repairs", ["Our plant is closed for maintenance."])


def _agent() -> agent.Agent:
    return agent.Agent(config.load(), client=object())


def _program(rules: dict[str, dict]) -> tuple[engine.Program, dict]:
    stored = {rid: schema.StoredRule(id=rid, rule=schema.Rule.model_validate(rule)) for rid, rule in rules.items()}
    program = engine.compile_rules(test_golden.DATA, [(rid, s.rule) for rid, s in stored.items()])
    return program, stored


def test_precheck_declines_stock_above_capacity() -> None:
    program, names = _program({"R1": golden_rules.R["ex13_R0"]})
    kind, text = _agent()._precheck(program, {"R1"}, names)
    assert kind == "decline" and "Hamburg" in text


def test_precheck_names_the_active_rule_when_floor_is_above_ceiling() -> None:
    program, names = _program({"R1": golden_rules.R["ex12_R1"], "R2": golden_rules.R["ex12_R2_all"]})
    kind, text = _agent()._precheck(program, {"R2"}, names)
    assert kind == "question" and "R1" in text and "45" in text


def test_precheck_passes_compatible_rules() -> None:
    program, names = _program({"R1": golden_rules.R["ex12_R1"], "R2": golden_rules.R["ex12_R2"]})
    assert _agent()._precheck(program, {"R2"}, names) is None


def _stop_supplier(active_rule: dict) -> dict:
    instance = _agent()
    instance.active = [schema.StoredRule(id="R1", rule=schema.Rule.model_validate(active_rule))]
    instance.next_id = 2
    stop = {"kind": "order_limit", "suppliers": {"names": ["Wiszelka Partners"]}, "params": {"max_units": 0}}
    reading = understand.Understanding.model_validate(
        {
            "outcome": "rules",
            "reason": "",
            "names": [],
            "add": [{"description": "Wiszelka stops", "quote": "Wiszelka stops", "rule": stop}],
            "remove_rule_ids": [],
        }
    )
    return instance._handle_rules("Wiszelka Partners stops all deliveries.", [], [], reading)


def test_a_data_gap_and_a_conflict_with_an_active_rule_are_named_together() -> None:
    reply = _stop_supplier({"kind": "min_stock", "products": {"names": ["Peanut Butter 350 g"]}, "params": {"days": 25}})
    assert reply["type"] == "question"
    assert "R1" in reply["text"] and "195" in reply["text"]


def test_a_data_gap_without_a_conflict_stays_a_data_gap() -> None:
    reply = _stop_supplier({"kind": "min_stock", "products": {"names": ["Jasmine Rice 1 kg"]}, "params": {"days": 10}})
    assert reply["type"] == "data_gap"
    assert "195" in reply["text"] and "R1" not in reply["text"]


def _country_reading(*matches: str | None) -> understand.Understanding:
    add = [
        {
            "description": country,
            "quote": country,
            "rule": {
                "kind": "min_stock",
                "products": {"supplied_from_countries": [country], "country_match": match},
                "params": {"days": 10},
            },
        }
        for country, match in zip(("Germany", "Poland"), matches)
    ]
    return understand.Understanding.model_validate(
        {"outcome": "rules", "reason": "", "names": [], "add": add, "remove_rule_ids": []}
    )


def test_an_answered_country_convention_covers_every_rule_of_the_request() -> None:
    assert agent.Agent._answered_country_match(_country_reading("any", None)) == "any"


@pytest.mark.parametrize("matches", [(None, None), ("any", "all")])
def test_an_unsettled_or_mixed_country_convention_is_not_copied(matches: tuple) -> None:
    assert agent.Agent._answered_country_match(_country_reading(*matches)) is None


class _FakeLlm:
    """Returns prepared answers per prompt name, in order, and records the inputs."""

    def __init__(self, answers: dict[str, list]):
        self.answers = {name: list(values) for name, values in answers.items()}
        self.inputs: list[tuple[str, str]] = []

    def structured(self, name, instructions, user_input, output):  # pylint: disable=unused-argument
        self.inputs.append((name, user_input))
        return self.answers[name].pop(0)


MESSAGE = "Keep 30 days of safety stock for all drinks."


def _reading(days: int) -> understand.Understanding:
    rule = {"kind": "min_stock", "products": {"categories": ["Drinks"]}, "params": {"days": days}}
    return understand.Understanding.model_validate(
        {
            "outcome": "rules",
            "reason": "",
            "names": [],
            "add": [{"description": "Drinks: 30 days", "quote": "30 days of safety stock", "rule": rule}],
            "remove_rule_ids": [],
        }
    )


def _verdict(problem: bool) -> verify.Verification:
    problems = [{"field": "values", "planner_says": "30 days", "entry_says": "45 days"}] if problem else []
    return verify.Verification.model_validate({"entries": [{"entry": 1, "problems": problems}], "missing": []})


def test_verify_match_keeps_the_reading() -> None:
    fake = _FakeLlm({verify.PROMPT_VERSION: [_verdict(False)]})
    reading, doubt = agent.Agent(config.load(), client=fake)._check_reading(_reading(30), MESSAGE, [], [])
    assert doubt is None and reading.add[0].rule.params.days == 30
    assert [name for name, _ in fake.inputs] == [verify.PROMPT_VERSION]


def test_verify_mismatch_reads_again_with_feedback() -> None:
    fake = _FakeLlm(
        {
            verify.PROMPT_VERSION: [_verdict(True), _verdict(False)],
            understand.PROMPT_VERSION: [_reading(30)],
        }
    )
    reading, doubt = agent.Agent(config.load(), client=fake)._check_reading(_reading(45), MESSAGE, [], [])
    assert doubt is None and reading.add[0].rule.params.days == 30
    second_input = fake.inputs[1][1]
    assert "<review>" in second_input and "45 days" in second_input


def test_verify_mismatch_twice_asks_with_both_readings() -> None:
    fake = _FakeLlm(
        {
            verify.PROMPT_VERSION: [_verdict(True), _verdict(True)],
            understand.PROMPT_VERSION: [_reading(45)],
        }
    )
    _, doubt = agent.Agent(config.load(), client=fake)._check_reading(_reading(45), MESSAGE, [], [])
    assert doubt is not None and "30 days" in doubt and "45 days" in doubt


def test_verify_never_asks_again_when_the_planner_answers() -> None:
    fake = _FakeLlm(
        {
            verify.PROMPT_VERSION: [_verdict(True), _verdict(True)],
            understand.PROMPT_VERSION: [_reading(45)],
        }
    )
    instance = agent.Agent(config.load(), client=fake)
    instance.context = agent.OpenContext(history=[], documents=[], asked=1)
    _, doubt = instance._check_reading(_reading(45), "Apply it as written.", [], [])
    assert doubt is None


def test_render_entry_shows_resolved_products_and_blocked_weeks() -> None:
    rule = schema.Rule.model_validate(
        {
            "kind": "order_limit",
            "suppliers": {"names": [test_golden.DATA["suppliers"][min(test_golden.DATA["suppliers"])]["name"]]},
            "weeks": {"every_n_weeks": 2, "from_week": 1, "mode": "except"},
            "params": {"max_units": 0},
        }
    )
    text = verify.render_entry(test_golden.DATA, rule)
    assert "orders blocked in weeks 2, 4" in text


def test_render_entry_shows_the_weeks_of_a_price_change() -> None:
    supplier = test_golden.DATA["suppliers"][min(test_golden.DATA["suppliers"])]["name"]
    later = schema.Rule.model_validate(
        {"kind": "price_change", "suppliers": {"names": [supplier]}, "weeks": {"from_week": 12},
         "params": {"percent_change": 10}}
    )
    always = schema.Rule.model_validate(
        {"kind": "price_change", "suppliers": {"names": [supplier]}, "params": {"percent_change": 10}}
    )
    assert "weeks 12, 13" in verify.render_entry(test_golden.DATA, later)
    assert "all plan weeks" in verify.render_entry(test_golden.DATA, always)


def test_render_entry_marks_a_data_gap_as_separate_from_the_reading() -> None:
    rule = schema.Rule.model_validate(
        {"kind": "order_limit", "suppliers": {"countries": ["Vietnam"]}, "params": {"max_units": 0}}
    )
    text = verify.render_entry(test_golden.DATA, rule)
    assert "data problem" in text and "judge the selection as written" in text
    assert '"countries":["Vietnam"]' in text


def _warehouse_floor(units: int, weeks: dict) -> dict:
    return {"kind": "warehouse_stock_min", "warehouses": ["Munich"], "weeks": weeks, "params": {"units": units}}


def test_precheck_declines_a_warehouse_floor_above_capacity() -> None:
    munich = next(w for w in test_golden.DATA["warehouses"].values() if w["name"] == "Munich")
    program, names = _program({"R1": _warehouse_floor(munich["capacity"] + 1, {"from_week": 5})})
    kind, text = _agent()._precheck(program, {"R1"}, names)
    assert kind == "decline" and "capacity" in text and f"{munich['capacity']:,}" in text


@pytest.mark.parametrize(("weeks", "declined"), [({"weeks": [1]}, True), ({"from_week": 5}, False)])
def test_precheck_declines_a_warehouse_floor_before_the_first_arrival(weeks: dict, declined: bool) -> None:
    data = test_golden.DATA
    munich = next(wid for wid, w in data["warehouses"].items() if w["name"] == "Munich")
    fixed = sum(dataset.checker.simulate(data, {})["end_stock"][pid, munich, 1] for pid in data["products"])
    program, names = _program({"R1": _warehouse_floor(fixed + 1, weeks)})
    result = _agent()._precheck(program, {"R1"}, names)
    if declined:
        kind, text = result
        assert kind == "decline" and "lead time" in text and "week 1" in text and f"{fixed:,}" in text
    else:
        assert result is None


def _single_lane_product() -> tuple[str, str, int]:
    """A product with one supplier and the longest lead time: (product, supplier, lead time)."""
    data = test_golden.DATA
    lanes = [(key, lane) for key, lane in data["lanes"].items() if lane["lead_time_weeks"] is not None]
    single = [
        (lane["lead_time_weeks"], key) for key, lane in lanes if sum(other[1] == key[1] for other, _ in lanes) == 1
    ]
    lead, (supplier_id, product_id) = max(single)
    return data["products"][product_id]["name"], data["suppliers"][supplier_id]["name"], lead


@pytest.mark.parametrize(("stop_weeks", "asked"), [({"from_week": 1, "to_week": 4}, True), ({"weeks": [6]}, False)])
def test_precheck_names_the_product_whose_floor_an_order_stop_makes_unreachable(stop_weeks: dict, asked: bool) -> None:
    product, supplier, _ = _single_lane_product()
    floor = {"kind": "min_stock", "products": {"names": [product]}, "warehouses": ["Munich"], "params": {"days": 60}}
    stop = {"kind": "order_limit", "suppliers": {"names": [supplier]}, "weeks": stop_weeks, "params": {"max_units": 0}}
    program, names = _program({"R1": floor, "R2": stop})
    result = _agent()._precheck(program, {"R2"}, names)
    if asked:
        kind, text = result
        assert kind == "question" and product in text and "Munich" in text and "R1" in text
    else:
        assert result is None


class _Clock:
    """A perf_counter that only moves when a test says so."""

    def __init__(self, now: float):
        self.now = now

    def __call__(self) -> float:
        return self.now


def _floor_rules(count: int) -> tuple[list[schema.StoredRule], dict]:
    rules = [
        schema.StoredRule(
            id=f"R{number}",
            rule=schema.Rule.model_validate({"kind": "min_stock", "products": {"all": True}, "params": {"days": number}}),
        )
        for number in range(1, count + 1)
    ]
    return rules, {stored.id: stored for stored in rules}


def test_diagnose_stops_when_the_call_budget_runs_out(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(1000.0)
    monkeypatch.setattr(agent.time, "perf_counter", clock)
    instance = _agent()
    instance._message_started = clock.now - 190.0  # the main solve already used most of the call
    solves = []

    def feasible(rules: list[schema.StoredRule]) -> str:
        solves.append([stored.id for stored in rules])
        clock.now += 20.0
        return "INFEASIBLE" if len(rules) == 6 else "OPTIMAL"

    monkeypatch.setattr(instance, "_feasible", feasible)
    rules, names = _floor_rules(6)
    kind, text = instance._diagnose(rules, {"R6"}, names, "INFEASIBLE")
    # 40 s left: the check of the new rule alone and one rule, then no time for more.
    assert len(solves) == 2 and clock.now - instance._message_started <= agent.CALL_BUDGET_SECONDS + 20.0
    assert kind == "question" and "R1" in text and "R2" not in text


def test_diagnose_without_time_left_names_all_constraint_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(1000.0)
    monkeypatch.setattr(agent.time, "perf_counter", clock)
    instance = _agent()
    instance._message_started = clock.now - agent.CALL_BUDGET_SECONDS
    monkeypatch.setattr(agent.plan_model.PlanModel, "solve", lambda *args: pytest.fail("no time for a solve"))
    rules, names = _floor_rules(3)
    kind, text = instance._diagnose(rules, {"R3"}, names, "UNKNOWN")
    assert kind == "question" and "R1" in text and "R2" in text and "within the time limit" in text


@pytest.mark.parametrize(("used", "expected"), [(None, 150.0), (30.0, 150.0), (200.0, 30.0)])
def test_a_feasibility_solve_ends_within_the_call_budget(
    monkeypatch: pytest.MonkeyPatch, used: float | None, expected: float
) -> None:
    clock = _Clock(1000.0)
    monkeypatch.setattr(agent.time, "perf_counter", clock)
    limits = []

    def solve(self, settings, hint=None):  # pylint: disable=unused-argument
        limits.append(settings.max_seconds)
        return types.SimpleNamespace(status="OPTIMAL")

    monkeypatch.setattr(agent.plan_model.PlanModel, "solve", solve)
    instance = agent.Agent(dataclasses.replace(config.load(), solver_max_seconds=150.0), client=object())
    instance._message_started = 0.0 if used is None else clock.now - used
    rules, _ = _floor_rules(1)
    assert instance._feasible(rules) == "OPTIMAL" and limits == [pytest.approx(expected)]


def test_a_finding_proposal_measures_the_call_from_its_own_start(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(1000.0)
    monkeypatch.setattr(agent.time, "perf_counter", clock)
    instance = _agent()
    instance._message_started = 1.0  # a message long ago
    seen = []
    monkeypatch.setattr(
        instance, "_handle_rules", lambda *args, **kwargs: seen.append(instance._call_seconds_left()) or {"text": ""}
    )
    finding = next(found for found in instance.mining.discoveries if found.affects_plan)
    instance.propose_finding(finding.id)
    assert seen == [agent.CALL_BUDGET_SECONDS]


def _mixed_country_answer(fallback_match: str | None) -> understand.Understanding:
    """The reading after the planner answered the mixed-country question with "only when all are there"."""
    add = [
        {"description": "Thailand: 45 days", "quote": "45 days",
         "rule": {"kind": "min_stock", "products": {"supplied_from_countries": ["Thailand"], "country_match": "all"},
                  "params": {"days": 45}}},
        {"description": "Others: 20 days", "quote": "20 days",
         "rule": {"kind": "min_stock",
                  "products": {"all": True, "exclude_supplied_from_countries": ["Thailand"],
                               "country_match": fallback_match},
                  "params": {"days": 20}}},
        {"description": "Mekoralis is in Malaysia", "quote": "Malaysia",
         "rule": {"kind": "data_fact", "suppliers": {"names": ["Mekoralis Trading"]},
                  "params": {"field": "country", "new_value": "Malaysia"}}},
    ]
    return understand.Understanding.model_validate(
        {"outcome": "rules", "reason": "", "names": [], "add": add, "remove_rule_ids": []}
    )


@pytest.mark.parametrize("fallback_match", [None, "all"])
def test_an_all_answer_leaves_no_mixed_country_product_without_a_rule(
    monkeypatch: pytest.MonkeyPatch, fallback_match: str | None
) -> None:
    instance = _agent()
    instance.context = agent.OpenContext(history=[], documents=[], asked=1)
    programs = []

    def precheck(program, new_ids, names):  # pylint: disable=unused-argument
        programs.append(program)
        return "decline", "stop before the solve"

    monkeypatch.setattr(instance, "_precheck", precheck)
    reply = instance._handle_rules("Only when all suppliers are in Thailand.", [], [], _mixed_country_answer(fallback_match))
    assert reply["type"] == "decline" and len(programs) == 1, reply
    data = test_golden.DATA
    names = {product["name"]: product_id for product_id, product in data["products"].items()}
    thailand = set(programs[0].compiled["R1"].scope["products"])
    others = set(programs[0].compiled["R2"].scope["products"])
    mixed = {names["Coconut Water 500 ml"], names["Coconut Milk 400 ml"]}
    assert not thailand & others and mixed <= others and not mixed & thailand
    assert thailand | others == set(data["products"])


NEW_LANE = {"kind": "lane_add", "suppliers": {"names": ["Wiszelka Partners"]},
            "products": {"names": ["Coconut Water 500 ml"]},
            "params": {"price": 1.0, "lead_time_weeks": 2, "min_order_quantity": 10}}
LATE_START = {"kind": "order_limit", "suppliers": {"names": ["Wiszelka Partners"]},
              "products": {"names": ["Coconut Water 500 ml"]}, "weeks": {"to_week": 3}, "params": {"max_units": 0}}


def _entries(*rules: dict) -> understand.Understanding:
    add = [{"description": rule["kind"], "quote": rule["kind"], "rule": rule} for rule in rules]
    return understand.Understanding.model_validate(
        {"outcome": "rules", "reason": "", "names": [], "add": add, "remove_rule_ids": []}
    )


def _verify_input(reading: understand.Understanding, active: list[schema.StoredRule] | None = None) -> str:
    active_view = [{"id": s.id, "quote": "", "rule": s.rule.model_dump(exclude_defaults=True)} for s in active or []]
    return verify.build_input(test_golden.DATA, active_view, [], "message", [], reading, None, active)


def test_verify_resolves_an_entry_that_depends_on_a_new_lane_of_the_same_message() -> None:
    text = _verify_input(_entries(NEW_LANE, LATE_START))
    assert "could not resolve" not in text
    assert "supply lanes: Wiszelka Partners -> Coconut Water 500 ml" in text and "orders blocked in weeks 1, 2, 3" in text


def test_verify_resolves_an_entry_that_depends_on_an_active_lane() -> None:
    active = [schema.StoredRule(id="R1", rule=schema.Rule.model_validate(NEW_LANE))]
    assert "orders blocked in weeks 1, 2, 3" in _verify_input(_entries(LATE_START), active)
    removed = _entries(LATE_START).model_copy(update={"remove_rule_ids": ["R1"]})
    assert "could not resolve" in _verify_input(removed, active)


def test_verify_keeps_the_text_of_an_entry_that_resolves_alone() -> None:
    floor = {"kind": "min_stock", "products": {"categories": ["Drinks"]}, "params": {"days": 30}}
    alone = verify.render_entry(test_golden.DATA, schema.Rule.model_validate(floor))
    assert alone in _verify_input(_entries(NEW_LANE, floor))
    active = [schema.StoredRule(id="R1", rule=schema.Rule.model_validate(NEW_LANE))]
    reading = _entries(floor)
    without_context = verify.build_input(test_golden.DATA, [], [], "message", [], reading, None)
    assert _verify_input(reading, active).split("<entries>")[1] == without_context.split("<entries>")[1]
    assert "could not resolve" in verify.render_entry(test_golden.DATA, schema.Rule.model_validate(LATE_START))

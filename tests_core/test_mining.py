"""Tests for the pattern finder of bonus track A (no model calls, no solves)."""

import datetime

import pytest

from app import config, dataset
from app.mining import discover, log
from app.rules import engine

DATA = dataset.load(str(config.load().db_path))


@pytest.fixture(scope="module")
def result() -> discover.MiningResult:
    return discover.discover_file(log.DEFAULT_LOG, DATA)


def _by_id(result: discover.MiningResult) -> dict[str, discover.Discovery]:
    return {found.id: found for found in result.discoveries}


# The real log --------------------------------------------------------------------------------


def test_real_log_gives_exactly_the_four_habits(result: discover.MiningResult) -> None:
    assert [found.id for found in result.discoveries] == [
        "rounding-mekoralis-trading-500",
        "pause-wiszelka-partners-02-16",
        "seasonal-drinks-up-05-07",
        "pause-castorella-alimentos-08-10",
    ]


def test_mekoralis_rounds_to_500(result: discover.MiningResult) -> None:
    found = _by_id(result)["rounding-mekoralis-trading-500"]
    assert found.rule.kind == "line_multiple" and found.rule.params.multiple == 500
    assert (found.evidence.support, found.evidence.against) == (90, 0)
    assert found.affects_plan and found.plan_weeks == list(range(1, 14))
    assert found.evidence.comments == {"full pallets only": 24}


def test_wiszelka_break_blocks_week_7_and_asks_how_long(result: discover.MiningResult) -> None:
    found = _by_id(result)["pause-wiszelka-partners-02-16"]
    assert found.rule.kind == "order_limit" and found.rule.params.max_units == 0
    assert found.rule.weeks.weeks == [7] and found.plan_weeks == [7]
    assert (found.evidence.support, found.evidence.against) == (9, 0)
    assert found.evidence.years == [2025, 2026]
    assert "weeks 5 to 9" in found.question


def test_habits_outside_the_plan_are_reported_but_change_nothing(result: discover.MiningResult) -> None:
    castorella = _by_id(result)["pause-castorella-alimentos-08-10"]
    assert not castorella.affects_plan and castorella.plan_weeks == []
    assert castorella.rule.weeks.from_date == "2027-08-01" and castorella.rule.weeks.to_date == "2027-08-31"
    drinks = _by_id(result)["seasonal-drinks-up-05-07"]
    assert not drinks.affects_plan
    assert drinks.rule.kind == "demand_change" and drinks.rule.params.percent_change == 16
    assert (drinks.evidence.support, drinks.evidence.against) == (30, 0)
    assert drinks.question


def test_one_time_decisions_do_not_become_rules(result: discover.MiningResult) -> None:
    rows = {row.id: row for row in log.load(log.DEFAULT_LOG)}
    supported = {row_id for found in result.discoveries for row_id in found.evidence.support_rows}
    one_time = {"truck was full", "enough stock", "stock count was wrong", "asked by sales", "retailer promotion", "product on hold"}
    assert not [row_id for row_id in supported if rows[row_id].comment in one_time]
    assert one_time <= {one_off.label for one_off in result.one_offs}


def test_every_change_is_either_explained_or_listed(result: discover.MiningResult) -> None:
    listed = sum(len(one_off.rows) for one_off in result.one_offs)
    assert result.explained + listed == result.changed_or_rejected


def test_rules_inside_the_plan_compile_to_checks(result: discover.MiningResult) -> None:
    inside = [found for found in result.discoveries if found.affects_plan]
    program = engine.compile_rules(DATA, [(found.id, found.rule) for found in inside])
    assert program.compiled["rounding-mekoralis-trading-500"].checks == [
        {"type": "multiple", "suppliers": [3], "products": None, "warehouses": None, "weeks": None, "multiple": 500}
    ]
    assert not program.issues("rounding-mekoralis-trading-500") and not program.issues("pause-wiszelka-partners-02-16")
    items = program.compiled["pause-wiszelka-partners-02-16"].checks[0]["items"]
    assert items and all(item[0] == 5 and item[3] == 7 and item[4] == 0 for item in items)


def test_same_log_gives_the_same_result() -> None:
    first = discover.discover_file(log.DEFAULT_LOG, DATA).model_dump()
    second = discover.discover_file(log.DEFAULT_LOG, DATA).model_dump()
    assert first == second


# A made-up log: the finder is not tuned to the real one ----------------------------------------


def _row(row_id: int, day: str, supplier: int, product: int, warehouse: int, suggested: int, action: str,
         final: int | None, comment: str = "") -> log.Row:
    return log.Row(row_id, datetime.date.fromisoformat(day), supplier, product, warehouse, suggested, action, final, comment)


def _made_up_log() -> list[log.Row]:
    rows: list[log.Row] = []
    add = rows.append
    # Brenkhof (2) is always rounded to 250, in 2025 and 2026.
    for index, (day, suggested) in enumerate(
        [("2025-01-13", 2120), ("2025-04-14", 3330), ("2025-09-08", 1890), ("2026-02-02", 2610), ("2026-06-01", 4010), ("2026-10-05", 2280)]
    ):
        add(_row(len(rows) + 1, day, 2, 8, 1 + index % 2, suggested, "changed", -(-suggested // 250) * 250))
    add(_row(len(rows) + 1, "2026-11-02", 2, 10, 1, 3000, "accepted", 3000))
    # Lotavana (1) is always rejected in the first week of March, in 2025 and 2026.
    for day in ("2025-03-03", "2026-03-02"):
        for product in (1, 2, 3):
            add(_row(len(rows) + 1, day, 1, product, 1, 3000, "rejected", None))
    for day in ("2025-02-10", "2025-03-24", "2026-02-09", "2026-03-23"):
        add(_row(len(rows) + 1, day, 1, 1, 1, 3000, "accepted", 3000))
    # Tomato Passata (18) in Munich is always cut back to 4,000.
    for day, suggested in [("2025-01-06", 4600), ("2025-05-05", 5200), ("2025-08-04", 4400), ("2026-01-05", 4900), ("2026-07-06", 6100)]:
        add(_row(len(rows) + 1, day, 6, 18, 2, suggested, "changed", 4000, "warehouse rack"))
    # A one-year event: six rejections of Siamelle (4) in June 2025 only.
    for product in (20, 1, 2, 3, 5, 6):
        add(_row(len(rows) + 1, "2025-06-16", 4, product, 1, 2500, "rejected", None, "strike"))
    # Noise: small changes in all directions.
    for index, day in enumerate(("2025-05-12", "2025-10-13", "2026-04-13", "2026-09-14")):
        add(_row(len(rows) + 1, day, 5, 22, 1, 3000, "changed", 3000 + (100 if index % 2 else -150), "truck was full"))
    return rows


def test_made_up_log_finds_its_own_habits() -> None:
    found = _by_id(discover.discover(_made_up_log(), DATA))
    rounding = found["rounding-brenkhof-produktion-250"]
    assert rounding.rule.params.multiple == 250 and rounding.evidence.against == 0
    pause = found["pause-lotavana-foods-03-02"]
    assert pause.plan_weeks == [9] and pause.rule.weeks.weeks == [9]
    assert pause.evidence.support == 6 and pause.evidence.against == 0
    cap = found["cap-product-warehouse-18-2-4000"]
    assert cap.rule.kind == "order_limit" and cap.rule.params.max_units == 4000
    assert cap.rule.warehouses == ["Munich"] and cap.rule.products.names == ["Tomato Passata 700 g"]


def test_made_up_log_keeps_one_year_events_and_noise_as_one_offs() -> None:
    result = discover.discover(_made_up_log(), DATA)
    assert not [found for found in result.discoveries if "siamelle" in found.id]
    reasons = {one_off.label: one_off.reason for one_off in result.one_offs}
    assert "all in 2025" in reasons["strike"]
    assert "truck was full" in reasons


def test_stricter_thresholds_find_less() -> None:
    strict = discover.Thresholds(min_support=10)
    found = {found.id for found in discover.discover_file(log.DEFAULT_LOG, DATA, strict).discoveries}
    assert "rounding-mekoralis-trading-500" in found
    assert "pause-castorella-alimentos-08-10" not in found


def test_evidence_says_when_the_habit_was_seen() -> None:
    found = _by_id(discover.discover(_made_up_log(), DATA))
    rounding = found["rounding-brenkhof-produktion-250"].evidence
    assert (rounding.first_seen, rounding.last_seen, rounding.stopped) == ("2025-01-13", "2026-11-02", False)
    pause = found["pause-lotavana-foods-03-02"].evidence
    assert (pause.first_seen, pause.last_seen, pause.stopped) == ("2025-03-03", "2026-03-02", False)
    assert "Seen from 03 Mar 2025 to 02 Mar 2026." in pause.summary


def test_a_habit_dropped_in_the_last_year_is_flagged_stopped() -> None:
    # Lotavana (1) was always rejected in early March 2023 to 2025; in March 2026 the planner ordered.
    rows = [
        _row(index + 1, day, 1, product, 1, 3000, "rejected", None)
        for index, (day, product) in enumerate(
            (day, product) for day in ("2023-03-06", "2024-03-04", "2025-03-03") for product in (1, 2, 3)
        )
    ]
    rows.append(_row(len(rows) + 1, "2026-03-02", 1, 1, 1, 3000, "accepted", 3000))
    found = _by_id(discover.discover(rows, DATA))["pause-lotavana-foods-03-03"]
    assert (found.evidence.support, found.evidence.against) == (9, 1)
    assert (found.evidence.first_seen, found.evidence.last_seen) == ("2023-03-06", "2025-03-03")
    assert found.evidence.stopped
    assert "Not applied since: in 2026" in found.evidence.summary
    assert discover.stopped_reason(found.evidence) == "last seen 2025-03-03; not applied since"


def test_real_log_habits_are_current(result: discover.MiningResult) -> None:
    seen = {found.id: (found.evidence.first_seen, found.evidence.last_seen) for found in result.discoveries}
    assert seen == {
        "rounding-mekoralis-trading-500": ("2024-12-02", "2026-12-14"),
        "pause-wiszelka-partners-02-16": ("2025-02-17", "2026-02-16"),
        "seasonal-drinks-up-05-07": ("2025-05-05", "2026-07-13"),
        "pause-castorella-alimentos-08-10": ("2025-08-11", "2026-08-31"),
    }
    assert not [found.id for found in result.discoveries if found.evidence.stopped]

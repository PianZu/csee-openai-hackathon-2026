"""Findings from the planner log inside Agnes (bonus track A): never active without /approve.

No model calls. One fixture solves the basic plan and two proposals with short solver times
(about one minute in all); the other tests need no solve.
"""

import dataclasses

import pytest

from app import agent, config

MEKORALIS = "rounding-mekoralis-trading-500"
WISZELKA = "pause-wiszelka-partners-02-16"
DRINKS = "seasonal-drinks-up-05-07"
CASTORELLA = "pause-castorella-alimentos-08-10"


def _settings(**changes) -> config.Settings:
    fast = {"basic_solver_time": 5.0, "solver_time": 5.0, "refine_gap": 1.0, "refine_budget": 0.0}
    return dataclasses.replace(config.load(), **{**fast, **changes})


def _status(instance: agent.Agent) -> dict[str, str]:
    return {found["id"]: found["status"] for found in instance.discoveries()["discoveries"]}


@pytest.fixture(scope="module")
def started() -> agent.Agent:
    instance = agent.Agent(_settings(), client=object())
    instance.start()
    return instance


@pytest.fixture()
def fresh() -> agent.Agent:
    """An agent without a basic plan, for the calls that end before any solve."""
    return agent.Agent(_settings(), client=object())


def test_findings_are_listed_with_evidence_and_status(fresh: agent.Agent) -> None:
    listed = fresh.discoveries()
    assert listed["available"] and listed["rows"] == 635
    assert _status(fresh) == {MEKORALIS: "new", WISZELKA: "new", DRINKS: "new", CASTORELLA: "new"}
    first = listed["discoveries"][0]
    assert first["evidence"]["support"] == 90 and first["rule"]["kind"] == "line_multiple"
    assert {one_off["label"] for one_off in listed["one_offs"]} >= {"truck was full", "enough stock"}


def test_a_finding_outside_the_plan_is_declined_and_stays_listed(fresh: agent.Agent) -> None:
    reply = fresh.propose_finding(DRINKS)
    assert reply["type"] == "decline" and "outside the plan" in reply["text"]
    assert fresh.pending is None and _status(fresh)[DRINKS] == "new"


def test_weeks_can_only_be_set_for_a_break(fresh: agent.Agent) -> None:
    assert fresh.propose_finding(MEKORALIS, [7])["type"] == "question"
    reply = fresh.propose_finding(WISZELKA, [7, 20])
    assert reply["type"] == "question" and "20" in reply["text"]
    assert fresh.pending is None


def test_rejecting_hides_nothing_but_marks_it(fresh: agent.Agent) -> None:
    reply = fresh.reject_finding(CASTORELLA)
    assert reply["type"] == "rejected" and fresh.active == []
    assert _status(fresh)[CASTORELLA] == "rejected"
    fresh.reset()
    assert _status(fresh)[CASTORELLA] == "new"


def test_unknown_finding_is_a_key_error(fresh: agent.Agent) -> None:
    with pytest.raises(KeyError):
        fresh.propose_finding("rounding-nobody-1")
    with pytest.raises(KeyError):
        fresh.reject_finding("rounding-nobody-1")


def test_without_a_log_the_finder_is_off() -> None:
    instance = agent.Agent(_settings(planner_log=None), client=object())
    assert instance.discoveries() == {"available": False, "discoveries": [], "one_offs": []}


def test_a_finding_is_only_a_proposal_until_approve(started: agent.Agent) -> None:
    started.reset()
    plan_before = started.plan()
    reply = started.propose_finding(MEKORALIS)
    assert reply["type"] == "proposal" and reply["finding"] == MEKORALIS
    assert "90 of 90" in reply["text"] and "R1" in reply["text"]
    assert _status(started)[MEKORALIS] == "proposed"
    assert started.rules() == {"rules": []} and started.plan() == plan_before

    started.approve()
    rules = started.rules()["rules"]
    assert [rule["id"] for rule in rules] == ["R1"] and rules[0]["rule"]["params"]["multiple"] == 500
    assert started.active[0].source == agent.LOG_SOURCE + MEKORALIS
    assert _status(started)[MEKORALIS] == "active"
    assert all(line["Quantity"] % 500 == 0 for line in started.plan()["orders"] if line["SupplierId"] == 3)

    again = started.propose_finding(MEKORALIS)
    assert again["type"] == "decline" and "R1" in again["text"]
    assert started.reject_finding(MEKORALIS)["type"] == "decline"


def test_the_planner_settles_the_weeks_of_a_break(started: agent.Agent) -> None:
    started.reset()
    reply = started.propose_finding(WISZELKA, [7, 8])
    assert reply["type"] == "proposal" and "Open question" not in reply["text"]
    assert started.pending.added[0].rule.weeks.weeks == [7, 8]
    started.reject_finding(WISZELKA)
    assert started.pending is None and started.active == []


def test_without_weeks_the_proposal_carries_the_open_question(started: agent.Agent) -> None:
    started.reset()
    reply = started.propose_finding(WISZELKA)
    assert reply["type"] == "proposal"
    assert "Open question" in reply["text"] and "weeks 5 to 9" in reply["text"]
    assert started.pending.added[0].rule.weeks.weeks == [7]


def test_a_stopped_habit_is_declined_with_the_reason(fresh: agent.Agent) -> None:
    found = next(found for found in fresh.mining.discoveries if found.id == MEKORALIS)
    found.evidence = found.evidence.model_copy(update={"last_seen": "2025-06-02", "stopped": True})
    reply = fresh.propose_finding(MEKORALIS)
    assert reply["type"] == "decline" and "last seen 2025-06-02; not applied since" in reply["text"]
    assert fresh.pending is None and _status(fresh)[MEKORALIS] == "new"
    assert fresh.discoveries()["discoveries"][0]["evidence"]["stopped"] is True

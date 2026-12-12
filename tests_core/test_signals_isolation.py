"""Bonus track B cannot harm the core or bonus track A.

No model calls: a fake client answers each prompt by its output type. The module fixture solves the
basic plan and a few proposals with short solver times; the other tests need no solve.
"""

import dataclasses

import pytest
from fastapi import testclient

from app import agent, config, llm, main, understand, verify
from app.rules import engine
from app.signals import assess, replies, sources
from tests_core import test_mining_agent, test_signals_api, test_signals_replies

COCONUT = test_signals_api.COCONUT
WISZELKA = test_signals_replies.WISZELKA
BREAK = f"{WISZELKA}--3"
NEW_PRODUCT = f"{WISZELKA}--2"
FINDING = test_mining_agent.MEKORALIS


def _reading(remove: list[str]) -> understand.Understanding:
    return understand.Understanding.model_validate(
        {"outcome": "rules" if remove else "nothing", "reason": "" if remove else "No rule here.", "names": [],
         "add": [], "remove_rule_ids": remove}
    )


class _FakeLlm:
    """News and replies as in the track B tests; planner messages from a queue; the verifier agrees."""

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.readings: list[understand.Understanding] = []
        self.news = test_signals_api._FakeLlm()  # pylint: disable=protected-access
        self.replies = test_signals_replies._FakeLlm()  # pylint: disable=protected-access

    def structured(self, name, instructions, user_input, output):
        if self.fail and output in (assess.Reading, replies.ReplyReading):
            raise llm.LlmError("The language model did not answer: timeout")
        if output is assess.Reading:
            return self.news.structured(name, instructions, user_input, output)
        if output is replies.ReplyReading:
            return self.replies.structured(name, instructions, user_input, output)
        if output is verify.Verification:
            return verify.Verification(entries=[], missing=[])
        return self.readings.pop(0)


def _settings(tmp_path) -> config.Settings:
    fast = {"basic_solver_time": 5.0, "solver_time": 5.0, "refine_gap": 1.0, "refine_budget": 0.0}
    return dataclasses.replace(config.load(), cache_path=tmp_path / "cache.sqlite", **fast)


def _client(settings: config.Settings, fake: _FakeLlm, solve: bool) -> testclient.TestClient:
    app = main.create_app(settings, start=False)
    app.state.agent.client = fake
    if solve:
        app.state.agent.start()
    else:
        app.state.agent.ready.set()  # these calls end before any solve
    return testclient.TestClient(app)


@pytest.fixture(scope="module")
def solved(tmp_path_factory) -> testclient.TestClient:
    return _client(_settings(tmp_path_factory.mktemp("isolation")), _FakeLlm(), solve=True)


def _snapshot(client: testclient.TestClient) -> tuple:
    return client.get("/rules").json(), client.get("/plan").json(), client.app.state.agent.pending


def _reply_status(client: testclient.TestClient, candidate_id: str) -> str:
    reply_id = candidate_id.split("--")[0]
    view = next(view for view in client.get("/signals/replies").json()["replies"] if view["id"] == reply_id)
    return next(candidate["status"] for candidate in view["candidates"] if candidate["id"] == candidate_id)


def _finding_status(client: testclient.TestClient) -> str:
    found = client.get("/discoveries").json()["discoveries"]
    return next(item["status"] for item in found if item["id"] == FINDING)


def test_reading_signals_leaves_rules_plan_and_open_proposal_alone(solved: testclient.TestClient) -> None:
    solved.post("/reset")
    assert solved.post(f"/discoveries/{FINDING}/propose").json()["type"] == "proposal"
    before = _snapshot(solved)
    assert before[2] is not None
    assert solved.post(f"/signals/news/{COCONUT}/assess").json()["assessed"]
    assert solved.post(f"/signals/replies/{WISZELKA}/read").json()["read"]
    solved.get("/signals/news")
    solved.get("/signals/replies")
    after = _snapshot(solved)
    assert after[:2] == before[:2] and after[2] is before[2]
    assert _finding_status(solved) == "proposed"


def test_a_model_error_in_track_b_is_a_question_and_changes_nothing(tmp_path) -> None:
    client = _client(_settings(tmp_path), _FakeLlm(fail=True), solve=False)
    before = _snapshot(client)
    news = client.post(f"/signals/news/{COCONUT}/assess")
    reply = client.post(f"/signals/replies/{WISZELKA}/read")
    assert news.status_code == 200 and news.json()["type"] == "question"
    assert reply.status_code == 200 and reply.json()["type"] == "question"
    assert _snapshot(client) == before
    client.app.state.agent.client.fail = False  # nothing was cached: a retry reads the reply
    assert client.post(f"/signals/replies/{WISZELKA}/read").json()["read"]


def test_the_core_works_without_the_bonus_folder(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args, **kwargs):
        raise FileNotFoundError("bonus/b_external_signal")

    monkeypatch.setattr(sources, "load_news", missing)
    monkeypatch.setattr(sources, "load_replies", missing)
    fake = _FakeLlm()
    client = _client(_settings(tmp_path), fake, solve=False)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/signals/news").json() == {"news": []}
    assert client.get("/signals/replies").json() == {"replies": []}
    assert client.post(f"/signals/replies/{WISZELKA}/read").status_code == 404
    fake.readings.append(_reading([]))
    assert client.post("/message", json={"text": "Hello", "files": []}).json()["type"] == "question"
    assert client.get("/rules").json() == {"rules": []}
    assert client.post("/approve").json()["orders"] == client.get("/plan").json()["orders"]


def test_a_reply_candidate_replaces_an_open_finding_proposal(solved: testclient.TestClient) -> None:
    solved.post("/reset")
    assert solved.post(f"/discoveries/{FINDING}/propose").json()["type"] == "proposal"
    assert _finding_status(solved) == "proposed"
    solved.post(f"/signals/replies/{WISZELKA}/read")
    assert solved.post(f"/signals/candidates/{BREAK}/propose").json()["type"] == "proposal"
    assert _finding_status(solved) == "new" and _reply_status(solved, BREAK) == "proposed"
    solved.post("/approve")
    sources_active = [stored.source for stored in solved.app.state.agent.active]
    assert sources_active == [agent.REPLY_SOURCE + BREAK]
    assert _finding_status(solved) == "new" and _reply_status(solved, BREAK) == "active"


def test_a_rule_from_a_reply_is_removed_through_chat_like_any_rule(solved: testclient.TestClient) -> None:
    solved.post("/reset")
    solved.post(f"/signals/replies/{WISZELKA}/read")
    solved.post(f"/signals/candidates/{NEW_PRODUCT}/propose")
    solved.post("/approve")
    rule_ids = [rule["id"] for rule in solved.get("/rules").json()["rules"]]
    assert len(rule_ids) == 2
    # The new lane is applied: the live rules compile to a model with the Wiszelka lane, and the plan
    # obeys both rules. At 1.49 euros with a minimum of 2,000 units the lane is dearer than the two
    # existing coconut milk lanes (1.35 and 1.44), so the cost-optimal plan may stay the basic plan;
    # the plan must not cost more than before.
    state = solved.app.state.agent
    program = engine.compile_rules(state.data, [(stored.id, stored.rule) for stored in state.active])
    wiszelka = next(sid for sid, supplier in state.data["suppliers"].items() if supplier["name"] == "Wiszelka Partners")
    milk = next(pid for pid, product in state.data["products"].items() if product["name"] == "Coconut Milk 400 ml")
    assert (wiszelka, milk) not in state.data["lanes"] and (wiszelka, milk) in program.data["lanes"]
    assert state.check["valid"] and state.check["all_rules_obeyed"]
    assert program.check_plan(solved.get("/plan").json()["orders"])["all_rules_obeyed"]
    assert state.check["cost"] <= state.basic_check["cost"]
    assert _reply_status(solved, NEW_PRODUCT) == "active"

    solved.app.state.agent.client.readings.append(_reading(rule_ids))
    reply = solved.post("/message", json={"text": f"Remove rules {' and '.join(rule_ids)}.", "files": []}).json()
    assert reply["type"] == "proposal" and all(f"Remove rule {rule_id}" in reply["text"] for rule_id in rule_ids)
    solved.post("/approve")
    assert solved.get("/rules").json() == {"rules": []}
    # The plan is the rule-free plan again: no order on the removed lane, all checks pass, and it costs no
    # more than the basic plan (the solver keeps the basic plan unless the new solve found a cheaper one).
    state = solved.app.state.agent
    orders = solved.get("/plan").json()["orders"]
    assert not [o for o in orders if (o["SupplierId"], o["ProductId"]) not in state.data["lanes"]]
    assert state.check["valid"] and state.check["all_rules_obeyed"]
    assert state.check["cost"] <= state.basic_check["cost"]
    assert _reply_status(solved, NEW_PRODUCT) == "new"

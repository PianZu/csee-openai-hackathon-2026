"""Bonus track B over HTTP: the /signals endpoints. No model calls and no solve."""

import dataclasses

import pytest
from fastapi import testclient

from app import config, main
from app.signals import assess, replies

COCONUT = "2027-01-05_thai_coconut_harvest"
COCOA = "2027-01-04_cocoa_record"
MEKORALIS = "reply_mekoralis_trading"


class _FakeLlm:
    """Answers news readings and reply readings by the prompt name."""

    def __init__(self):
        self.names: list[str] = []

    def structured(self, name, instructions, user_input, output):  # pylint: disable=unused-argument
        self.names.append(name)
        if output is assess.Reading:
            coconut = "Drought cuts Thai coconut harvest" in user_input
            return assess.Reading.model_validate(
                {
                    "relevance": "affects_plan" if coconut else "not_relevant",
                    "reason": "Coconut products are rationed." if coconut else "No product of ours.",
                    "products": ["Coconut Water 500 ml"] if coconut else [],
                    "suppliers": ["Lotavana Foods"] if coconut else [],
                    "alternatives": [],
                    "effects": ["less_quantity"] if coconut else [],
                    "from_date": None,
                    "to_date": None,
                    "quote": "Drought cuts Thai coconut harvest by a third" if coconut else "Cocoa price reaches a new record",
                }
            )
        return replies.ReplyReading.model_validate(
            {
                "summary": "Mekoralis is closed for Tet.",
                "items": [
                    {
                        "statement": "unclear",
                        "description": "Closed for Tet in the first half of February.",
                        "quote": "we are closed for Tet in the first half of February",
                        "rules": [],
                        "question": "On which dates is Mekoralis Trading closed for Tet?",
                    }
                ],
            }
        )


@pytest.fixture()
def client(tmp_path) -> testclient.TestClient:
    settings = dataclasses.replace(config.load(), basic_solver_time=5.0, cache_path=tmp_path / "cache.sqlite")
    app = main.create_app(settings, start=False)
    app.state.agent.client = _FakeLlm()
    app.state.agent.ready.set()  # these calls end before any solve
    return testclient.TestClient(app)


def test_news_are_listed_before_any_model_call(client: testclient.TestClient) -> None:
    news = client.get("/signals/news").json()["news"]
    assert len(news) == 6 and not any(item["assessed"] for item in news)
    assert client.app.state.agent.client.names == []


def test_assessing_news_gives_the_judgement_and_the_drafts(client: testclient.TestClient) -> None:
    found = client.post(f"/signals/news/{COCONUT}/assess").json()
    assert found["assessed"] and found["assessment"]["relevance"] == "affects_plan"
    roles = {draft["supplier"]: draft["role"] for draft in found["drafts"]}
    assert roles["Lotavana Foods"] == "hit" and roles["Castorella Alimentos"] == "current"
    assert all(draft["status"] == "draft" for draft in found["drafts"])
    client.post(f"/signals/news/{COCOA}/assess")
    listed = client.get("/signals/news").json()["news"]
    assert [item["id"] for item in listed[:2]] == [COCONUT, COCOA]  # relevant first
    assert listed[1]["drafts"] == []


def test_reading_news_and_replies_changes_no_rule_and_no_plan(client: testclient.TestClient) -> None:
    client.post(f"/signals/news/{COCONUT}/assess")
    client.post(f"/signals/replies/{MEKORALIS}/read")
    assert client.get("/rules").json() == {"rules": []}
    assert client.app.state.agent.pending is None


def test_an_unclear_reply_statement_comes_back_as_a_question(client: testclient.TestClient) -> None:
    view = client.post(f"/signals/replies/{MEKORALIS}/read").json()
    assert view["read"] and view["candidates"][0]["status"] == "question"
    reply = client.post(f"/signals/candidates/{MEKORALIS}--1/propose").json()
    assert reply["type"] == "question" and "Tet" in reply["text"]
    listed = {item["id"]: item for item in client.get("/signals/replies").json()["replies"]}
    assert listed[MEKORALIS]["read"] and not listed["reply_lotavana_foods"]["read"]


def test_unknown_ids_give_404(client: testclient.TestClient) -> None:
    assert client.post("/signals/news/nope/assess").status_code == 404
    assert client.post("/signals/replies/nope/read").status_code == 404
    assert client.post(f"/signals/candidates/{MEKORALIS}--1/propose").status_code == 404  # reply not read yet
    assert client.post("/signals/candidates/nope--1/reject").status_code == 404


def test_a_candidate_call_is_recorded_for_the_planner_ui(client: testclient.TestClient) -> None:
    client.post(f"/signals/replies/{MEKORALIS}/read")
    client.post(f"/signals/candidates/{MEKORALIS}--1/propose")
    state = client.get("/ui/state").json()
    entry = next(item for item in state["log"] if item.get("kind") == "supplier_reply")
    assert entry["finding"] == f"{MEKORALIS}--1" and "Mekoralis Trading" in entry["text"]
    assert state["pending"] is None and not state["busy"]

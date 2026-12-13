"""The planner UI routes: safe file types, stale-approval guard, and no effect on the judge calls.

No model calls and no network. One module fixture solves the basic plan and one proposal from the
planner log (bonus track A) with short solver times; the tests reuse that proposal.
"""

import base64
import dataclasses
import types
from pathlib import Path

import pytest
from fastapi import testclient

from app import config, main, ui

MEKORALIS = "rounding-mekoralis-trading-500"
STALE = {"detail": "The proposal changed; reload."}


def _settings() -> config.Settings:
    fast = {"basic_solver_time": 5.0, "solver_time": 5.0, "refine_gap": 1.0, "refine_budget": 0.0}
    return dataclasses.replace(config.load(), api_key=None, cache_path=Path(":memory:"), **fast)


@pytest.fixture(scope="module")
def service():
    app = main.create_app(_settings(), start=False)
    app.state.agent.client = object()
    app.state.agent.start()
    client = testclient.TestClient(app)
    reply = client.post(f"/discoveries/{MEKORALIS}/propose").json()
    assert reply["type"] == "proposal"
    saved = app.state.agent.pending
    assert saved is not None
    return client, app, saved, reply


@pytest.fixture()
def proposed(service):
    """A fresh session with the saved proposal open, as a run of the session made it. Returns its run id."""
    client, app, saved, reply = service
    client.post("/reset")
    state, session = app.state.agent, app.state.session
    with state.lock:
        session.begin("Propose the habit from the planner log", [], "finding", MEKORALIS)
        state.pending = saved
        session.finish(reply)
    run_id = client.get("/ui/state").json()["pending"]["run_id"]
    return client, run_id


def test_an_uploaded_html_file_comes_back_as_plain_text(service) -> None:
    client, app, _, _ = service
    page = base64.b64encode(b"<script>alert(1)</script>").decode()
    app.state.agent.client = object()
    client.post("/message", json={"text": "see file", "files": [{"name": "x.html", "content_base64": page}]})
    run = client.get("/ui/state").json()["last"]["run"]
    response = client.get(f"/ui/file/{run}/x.html")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_files_outside_their_folder_are_not_served(service) -> None:
    client = service[0]
    for path in ("/web/..%2Fmain.py", "/web/../main.py", "/ui/sample/..%2F..%2FREADME.md"):
        assert client.get(path).status_code == 404
    page = client.get("/")
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers["x-content-type-options"] == "nosniff"


def test_a_stale_run_id_changes_nothing(proposed) -> None:
    client, run_id = proposed
    plan, rules = client.get("/plan").json(), client.get("/rules").json()
    for path in ("/ui/approve", "/ui/discard"):
        for body in ({"run_id": run_id + 1}, {"run_id": None}, {}):
            response = client.post(path, json=body)
            assert response.status_code == 409 and response.json() == STALE
    assert client.get("/plan").json() == plan and client.get("/rules").json() == rules
    assert client.get("/ui/state").json()["pending"]["run_id"] == run_id


def test_the_current_run_id_approves(proposed) -> None:
    client, run_id = proposed
    response = client.post("/ui/approve", json={"run_id": run_id})
    assert response.status_code == 200 and response.json()["explanation"]
    assert [rule["id"] for rule in client.get("/rules").json()["rules"]] == ["R1"]
    state = client.get("/ui/state").json()
    assert state["pending"] is None and state["approved_runs"] == [run_id]
    assert client.post("/ui/approve", json={"run_id": run_id}).status_code == 409


def test_discard_clears_the_proposal_and_keeps_active_rules(proposed, service) -> None:
    client, run_id = proposed
    client.post("/approve")
    rules = client.get("/rules").json()
    assert rules["rules"]
    _, app, saved, reply = service
    state, session = app.state.agent, app.state.session
    with state.lock:
        session.begin("again", [], "finding", MEKORALIS)
        state.pending = saved
        session.finish(reply)
    second = client.get("/ui/state").json()["pending"]["run_id"]
    assert client.post("/ui/discard", json={"run_id": run_id}).status_code == 409
    assert client.post("/ui/discard", json={"run_id": second}).json() == {"status": "ok"}
    assert state.pending is None and client.get("/rules").json() == rules


def test_ui_state_does_not_change_the_plan_or_rules(proposed) -> None:
    client, _ = proposed
    plan, rules = client.get("/plan").json(), client.get("/rules").json()
    for _ in range(3):
        client.get("/ui/state")
    assert client.get("/plan").json() == plan and client.get("/rules").json() == rules


def test_the_judge_approve_with_an_empty_body_still_works(proposed) -> None:
    client, _ = proposed
    response = client.post("/approve")
    assert response.status_code == 200 and "orders" in response.json()
    assert [rule["id"] for rule in client.get("/rules").json()["rules"]] == ["R1"]
    assert client.post("/approve", json={}).status_code == 200


def test_unchanged_orders_explanation_uses_line_and_loss_facts():
    rule = types.SimpleNamespace(kind="lost_sales_max", params=types.SimpleNamespace(value=0, units=None))
    comparison = {
        "lines": {"added": 0, "removed": 0, "changed": 0},
        "products": [{"in_scope": True, "lost_before": 0}, {"in_scope": True, "lost_before": 0}],
        "all_products": False,
        "focus_products": 2,
        "cost_delta": 0,
    }
    added = [types.SimpleNamespace(rule=rule)]
    assert "zero lost sales" in ui.unchanged_orders_reason(comparison, added)
    comparison["lines"]["changed"] = 1
    assert ui.unchanged_orders_reason(comparison, added) is None

    comparison["lines"]["changed"] = 0
    comparison["focus_products"] = 3
    assert ui.unchanged_orders_reason(comparison, added) == (
        "The current orders already satisfy these rules, so no orders need to change."
    )
    comparison["focus_products"] = 2
    comparison["products"][0]["lost_before"] = 1
    assert "zero lost sales" not in ui.unchanged_orders_reason(comparison, added)

"""Bonus track B, step 3: constraints from supplier replies, one proposal each, never active without /approve.

No model calls: a fake client returns prepared readings. One fixture solves the basic plan with short
solver times; the other tests need no solve.
"""

import dataclasses

import pytest

from app import agent, config, dataset, understand
from app.rules import kinds, schema
from app.signals import replies, sources

SETTINGS = config.load()
DATA = dataset.load(str(SETTINGS.db_path))
REPLIES = {reply.id: reply for reply in sources.load_replies(DATA["suppliers"])}
WISZELKA = "reply_wiszelka_partners"
MEKORALIS = "reply_mekoralis_trading"
SIAMELLE = "reply_siamelle_naturals"


def _item(statement: str, quote: str, rules: list[dict] | None = None, question: str = "") -> dict:
    return {"statement": statement, "description": quote, "quote": quote, "rules": rules or [], "question": question}


READINGS = {
    WISZELKA: replies.ReplyReading.model_validate(
        {
            "summary": "Wiszelka offers coconut milk from week 3 and closes in weeks 7 and 8.",
            "items": [
                _item("not_relevant", "we do not make coconut products ourselves"),
                _item(
                    "constraint",
                    "Coconut Milk 400 ml: 1.49 euros per unit",
                    [
                        {
                            "kind": "lane_add",
                            "products": {"names": ["Coconut Milk 400 ml"]},
                            "suppliers": {"names": ["Wiszelka Partners"]},
                            "params": {"price": 1.49, "lead_time_weeks": 4, "min_order_quantity": 2000},
                        },
                        {
                            "kind": "order_limit",
                            "products": {"names": ["Coconut Milk 400 ml"]},
                            "weeks": {"from_week": 1, "to_week": 2},
                            "params": {"max_units": 0},
                        },
                    ],
                ),
                _item(
                    "constraint",
                    "Our winter break is from 15 to 28 February. We accept no orders in these two weeks.",
                    [
                        {
                            "kind": "order_limit",
                            "description": "No orders with Wiszelka Partners from 15 to 28 February.",
                            "suppliers": {"names": ["Wiszelka Partners"]},
                            "weeks": {"from_date": "2027-02-15", "to_date": "2027-02-28"},
                            "params": {"max_units": 0},
                        }
                    ],
                ),
            ],
        }
    ),
    MEKORALIS: replies.ReplyReading.model_validate(
        {
            "summary": "Mekoralis limits chips and is closed for Tet.",
            "items": [
                _item("no_change", "Price and minimum quantity stay as they are."),
                _item(
                    "unclear",
                    "we are closed for Tet in the first half of February",
                    question="On which dates is Mekoralis Trading closed for Tet?",
                ),
            ],
        }
    ),
    SIAMELLE: replies.ReplyReading.model_validate(
        {
            "summary": "Nothing changes.",
            "items": [_item("not_relevant", "Siamelle Naturals does not produce coconut products.")],
        }
    ),
}


class _FakeLlm:
    def __init__(self):
        self.calls: list[str] = []

    def structured(self, name, instructions, user_input, output):  # pylint: disable=unused-argument
        reply_id = next(reply_id for reply_id, reply in REPLIES.items() if reply.text in user_input)
        self.calls.append(reply_id)
        return READINGS[reply_id]


def _settings() -> config.Settings:
    fast = {"basic_solver_time": 5.0, "solver_time": 5.0, "refine_gap": 1.0, "refine_budget": 0.0}
    return dataclasses.replace(SETTINGS, **fast)


def _status(instance: agent.Agent, reply_id: str) -> list[str]:
    view = next(view for view in instance.supplier_replies()["replies"] if view["id"] == reply_id)
    return [candidate["status"] for candidate in view["candidates"]]


@pytest.fixture(scope="module")
def started() -> agent.Agent:
    instance = agent.Agent(_settings(), client=_FakeLlm())
    instance.start()
    return instance


@pytest.fixture()
def fresh() -> agent.Agent:
    return agent.Agent(_settings(), client=_FakeLlm())


# Code checks the model -------------------------------------------------------------------------


def _checked(*items: dict) -> list[replies.Candidate]:
    reading = replies.ReplyReading.model_validate({"summary": "", "items": list(items)})
    return replies.check(REPLIES[WISZELKA], "Wiszelka Partners", reading).candidates


BREAK = "We accept no orders in these two weeks."


def test_the_replying_supplier_is_added_when_the_model_left_it_out() -> None:
    (candidate,) = _checked(_item("constraint", BREAK, [{"kind": "order_limit", "params": {"max_units": 0}}]))
    assert candidate.proposable and candidate.rules[0].suppliers.names == ["Wiszelka Partners"]


def test_a_reply_cannot_set_rules_for_another_supplier() -> None:
    other = {"kind": "order_limit", "suppliers": {"names": ["Lotavana Foods"]}, "params": {"max_units": 0}}
    (candidate,) = _checked(_item("constraint", BREAK, [other]))
    assert candidate.statement == "unclear" and not candidate.rules
    assert "comes from Wiszelka Partners" in candidate.notes[0]


def test_demand_and_stock_rules_are_not_a_suppliers_to_set() -> None:
    demand = {"kind": "demand_change", "products": {"all": True}, "params": {"percent_change": 50}}
    (candidate,) = _checked(_item("constraint", BREAK, [demand]))
    assert not candidate.proposable and "not a supplier's to set" in candidate.notes[0]


def test_a_quote_that_is_not_in_the_reply_blocks_the_proposal() -> None:
    rule = {"kind": "order_limit", "params": {"max_units": 0}}
    (candidate,) = _checked(_item("constraint", "We close for the whole of March.", [rule]))
    assert candidate.statement == "unclear" and not candidate.quote_found and candidate.question


def test_rules_on_other_statements_are_dropped() -> None:
    rule = {"kind": "order_limit", "params": {"max_units": 0}}
    (candidate,) = _checked(_item("no_change", BREAK, [rule]))
    assert candidate.rules == [] and candidate.notes


def test_the_reading_uses_the_rule_guide_of_the_core() -> None:
    guide = replies._rule_guide()  # pylint: disable=protected-access
    assert guide.startswith("# Rule kinds") and "lane_add" in guide and "# Active rules" not in guide
    assert schema.Rule.model_validate(READINGS[WISZELKA].items[1].rules[0].model_dump()).kind == "lane_add"


def test_the_rule_guide_lists_every_supplier_kind_and_survives_a_renamed_heading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    guide = replies._rule_guide()  # pylint: disable=protected-access
    supplier_kinds = [name for name, kind in kinds.KINDS.items() if kind.supplier_allowed]
    assert supplier_kinds and all(f"- {name}:" in guide for name in supplier_kinds)
    renamed = understand.INSTRUCTIONS.replace("# Active rules and changes", "# Earlier rules")
    monkeypatch.setattr(understand, "INSTRUCTIONS", renamed)
    assert replies._rule_guide() == guide  # pylint: disable=protected-access


# Inside Agnes ----------------------------------------------------------------------------------


def test_replies_are_listed_unread_until_read(fresh: agent.Agent) -> None:
    listed = fresh.supplier_replies()["replies"]
    assert len(listed) == 6 and not any(view["read"] for view in listed)
    assert fresh.client.calls == []


def test_reading_a_reply_changes_no_rule_and_no_plan(fresh: agent.Agent) -> None:
    view = fresh.read_reply(WISZELKA)
    assert view["read"] and view["useful"] and view["supplier"] == "Wiszelka Partners"
    assert _status(fresh, WISZELKA) == ["nothing_to_do", "new", "new"]
    assert fresh.pending is None and fresh.active == []
    fresh.read_reply(WISZELKA)
    assert fresh.client.calls == [WISZELKA]  # read once per reply


def test_a_reply_with_nothing_useful_says_so(fresh: agent.Agent) -> None:
    view = fresh.read_reply(SIAMELLE)
    assert view["useful"] is False and _status(fresh, SIAMELLE) == ["nothing_to_do"]
    reply = fresh.propose_candidate(f"{SIAMELLE}--1")
    assert reply["type"] == "decline" and fresh.pending is None


def test_an_unclear_constraint_is_asked_and_not_proposed(fresh: agent.Agent) -> None:
    fresh.read_reply(MEKORALIS)
    reply = fresh.propose_candidate(f"{MEKORALIS}--2")
    assert reply["type"] == "question" and "Tet" in reply["text"] and fresh.pending is None


def test_unknown_candidates_raise_key_error(fresh: agent.Agent) -> None:
    with pytest.raises(KeyError):
        fresh.propose_candidate(f"{WISZELKA}--1")  # not read yet
    fresh.read_reply(WISZELKA)
    with pytest.raises(KeyError):
        fresh.propose_candidate(f"{WISZELKA}--9")


def test_one_constraint_becomes_a_proposal_and_only_approve_activates_it(started: agent.Agent) -> None:
    started.reset()
    started.read_reply(WISZELKA)
    before = list(started.orders)
    reply = started.propose_candidate(f"{WISZELKA}--3")
    assert reply["type"] == "proposal" and reply["candidate"] == f"{WISZELKA}--3"
    assert reply["text"].startswith('Wiszelka Partners replied: "Our winter break')
    assert started.orders == before and started.active == []
    assert _status(started, WISZELKA) == ["nothing_to_do", "new", "proposed"]
    started.approve()
    assert [stored.source for stored in started.active] == [f"supplier reply: {WISZELKA}--3"]
    assert not [o for o in started.orders if o["SupplierId"] == 5 and o["OrderWeek"] in (7, 8)]
    assert _status(started, WISZELKA) == ["nothing_to_do", "new", "active"]
    assert started.propose_candidate(f"{WISZELKA}--3")["type"] == "decline"
    assert started.reject_candidate(f"{WISZELKA}--3")["type"] == "decline"


def test_a_new_product_comes_with_its_first_order_week(started: agent.Agent) -> None:
    started.reset()
    started.read_reply(WISZELKA)
    reply = started.propose_candidate(f"{WISZELKA}--2")
    assert reply["type"] == "proposal"
    assert [stored.rule.kind for stored in started.pending.added] == ["lane_add", "order_limit"]
    started.approve()
    milk = [o for o in started.orders if o["SupplierId"] == 5 and o["ProductId"] == 14]
    assert all(order["OrderWeek"] >= 3 for order in milk)


def test_a_rejected_candidate_is_marked_and_reset_clears_it(started: agent.Agent) -> None:
    started.reset()
    started.read_reply(WISZELKA)
    assert started.reject_candidate(f"{WISZELKA}--2")["type"] == "rejected"
    assert _status(started, WISZELKA)[1] == "rejected"
    started.reset()
    assert _status(started, WISZELKA)[1] == "new"

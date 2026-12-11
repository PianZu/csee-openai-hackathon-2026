"""Tests for file ingest and the deterministic prechecks of the agent (no model calls)."""

import base64
import pathlib

from app import agent, config, ingest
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

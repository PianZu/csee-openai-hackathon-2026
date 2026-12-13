"""Compatibility of the rule compiler and the existing model contracts."""

import hashlib
import json
from typing import Literal

import pytest
from pydantic import ValidationError

from app import ingest, llm, understand, verify
from app.rules import engine, kinds, schema
from app.signals import replies, sources
from tests_core import golden_rules, test_golden


class RecordedRequests:
    def __init__(self):
        self.payloads = {}

    def structured(self, name, instructions, user_input, output):
        self.payloads[name] = {
            "instructions": instructions,
            "input": user_input,
            "text": {"format": {
                "type": "json_schema", "name": name, "schema": llm.strict_schema(output), "strict": True,
            }},
        }
        if output is replies.ReplyReading:
            return replies.ReplyReading(summary="", items=[])
        return None


def request_digests():
    client = RecordedRequests()
    data = test_golden.DATA
    text = "Apply the attached supplier closure."
    quote = "Brenkhof is closed from 25 January to 7 February."
    documents = [ingest.Document("closure.txt", [ingest.Segment("F1.1", quote)])]
    reading = understand.Understanding(
        outcome="rules", reason="", names=[], remove_rule_ids=[],
        add=[understand.ProposedRule(
            description="Brenkhof closure", quote=quote,
            rule=schema.Rule.model_validate(golden_rules.R["ex08_R1"]),
        )],
    )
    understand.understand(client, data, [], [], text, documents)
    verify.verify(client, data, [], [], text, documents, reading)
    supplier_id = next(key for key, supplier in data["suppliers"].items() if supplier["name"] == "Brenkhof Produktion")
    replies.read(client, sources.Reply("closure", "Brenkhof Produktion", "Closure", quote, quote, supplier_id), data)
    return {
        name: hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()
        for name, payload in client.payloads.items()
    }


def test_internal_registration_preserves_existing_model_requests(monkeypatch):
    class CountryCorrection(schema.Rule):
        kind: Literal["country_correction"]

    monkeypatch.setitem(
        kinds.KINDS, "country_correction",
        kinds.Kind("country_correction", kinds.compile_data_fact, phase=kinds.CompilationPhase.FACT),
    )
    saved = golden_rules.R["ex11_fact_siamelle"]
    correction = CountryCorrection.model_validate({**saved, "kind": "country_correction"})
    stock = schema.Rule.model_validate(golden_rules.R["ex11_R1"])
    program = engine.compile_rules(test_golden.DATA, [("R1", stock), ("F1", correction)])
    legacy = engine.compile_rules(test_golden.DATA, [("R1", stock), ("F1", schema.Rule.model_validate(saved))])
    assert program.supplier_countries == legacy.supplier_countries
    assert program.checker_rules() == legacy.checker_rules()
    with pytest.raises(ValidationError):
        schema.Rule.model_validate(correction.model_dump())

    # Captured before the registry refactor, including field order in the strict schemas.
    assert request_digests() == {
        "understand-v6": "f86948ab2ccd3641b36e5b2403383019e76f0c24677388d0b016a86406890fff",
        "verify-v1": "f5b1a8be41a0c45554e31b09778c73d7fc81e7dad2d00f513e6a165fec196b67",
        "signal-reply-v1": "67fa7c2dd2a77f0993165e83c531de22f7c33f6843e7cf108e574c22fafd2ba5",
    }

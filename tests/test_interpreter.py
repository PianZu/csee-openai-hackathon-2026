import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "legacy"))  # the old interpreter lives in legacy/
from interpreter import DEFAULT_MODEL, interpret_message  # noqa: E402

DB = ROOT / "data/db.sqlite"


def proposal(days, category, warehouse=None):
    return {"type": "proposal", "text": "", "constraints": [{
        "kind": "safety_stock", "days": days, "category": category, "warehouse": warehouse,
    }]}


class InterpreterTests(unittest.TestCase):
    def test_ex01_structured_request_and_scope(self):
        output = proposal(30, "Drinks")
        response = {"status": "completed", "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(output)}]}
        ]}
        message = json.loads((ROOT / "examples/cases/ex-01.json").read_text())["turns"][0]["say"]
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test", "OPENAI_MODEL": DEFAULT_MODEL}):
            with patch("interpreter.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as send:
                result = interpret_message(message, DB)
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload["model"], "gpt-6-luna")
        self.assertTrue(payload["text"]["format"]["strict"])
        rule = result["change"]["rule"]
        self.assertEqual(rule["semantic_rule"]["source_text"], message)
        self.assertEqual(rule["constraints"], [{
            "kind": "safety_stock",
            "scope": {"product_ids": [7, 8, 9, 10, 11, 12], "warehouse_ids": [1, 2]},
            "parameters": {"days": 30},
        }])

    def test_validation_and_model_outcomes(self):
        cases = [
            ("proposal", 0, "Drinks", "question"),
            ("proposal", 30, "Invented category", "question"),
            ("question", None, None, "question"),
            ("decline", None, None, "decline"),
        ]
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            for outcome, days, category, expected in cases:
                with self.subTest(outcome=outcome, days=days, category=category):
                    with patch("interpreter._interpret_with_openai", return_value=proposal(days, category) if outcome == "proposal" else {
                        "type": outcome, "text": "Reason", "constraints": [],
                    }):
                        self.assertEqual(interpret_message("Planner message", DB)["type"], expected)

    def test_named_warehouse_scope(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=proposal(25, "Drinks", "Hamburg")):
                result = interpret_message("Keep 25 days of safety stock for drinks in Hamburg.", DB)
        rule = result["change"]["rule"]
        self.assertEqual(rule["semantic_rule"]["constraints"][0]["scope"]["warehouse"], "Hamburg")
        self.assertEqual(rule["constraints"][0]["scope"]["warehouse_ids"], [1])

    def test_multiple_targets_in_one_proposal(self):
        output = proposal(25, "Snacks", "Hamburg")
        output["constraints"].extend(proposal(15, "Snacks", "Munich")["constraints"])
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Different targets for snacks", DB)
        constraints = result["change"]["rule"]["constraints"]
        self.assertEqual([(c["scope"]["warehouse_ids"], c["parameters"]["days"]) for c in constraints],
                         [([1], 25), ([2], 15)])

    def test_supplier_closure_resolves_and_sorts_weeks(self):
        output = {"type": "proposal", "text": "", "constraints": [{
            "kind": "supplier_closure", "supplier": "Wiszelka Partners", "weeks": [6, 4, 5, 4],
        }]}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Wiszelka is closed in weeks 4 through 6.", DB)
        self.assertEqual(result["change"]["rule"]["constraints"], [{
            "kind": "supplier_closure", "scope": {"supplier_ids": [5], "weeks": [4, 5, 6]},
            "parameters": {},
        }])

    def test_minimum_stock_at_product_level(self):
        cases = [
            ("Olive Oil 500 ml", None, 500, [17], [1, 2]),
            ("Ginger Shot 60 ml", "Munich", 300, [8], [2]),
        ]
        for product, warehouse, units, product_ids, warehouse_ids in cases:
            with self.subTest(product=product):
                output = {"type": "proposal", "text": "", "constraints": [{
                    "kind": "minimum_stock", "product": product, "warehouse": warehouse, "units": units,
                }]}
                with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
                    with patch("interpreter._interpret_with_openai", return_value=output):
                        result = interpret_message(f"Keep {units} units of {product}.", DB)
                self.assertEqual(result["change"]["rule"]["constraints"], [{
                    "kind": "minimum_stock",
                    "scope": {"product_ids": product_ids, "warehouse_ids": warehouse_ids},
                    "parameters": {"units": units},
                }])

    def test_invalid_rule_data_does_not_stage_a_proposal(self):
        cases = [
            ({"kind": "supplier_closure", "supplier": "Unknown", "weeks": [1]}, "question"),
            ({"kind": "supplier_closure", "supplier": "Wiszelka Partners", "weeks": [14]}, "question"),
            ({"kind": "supplier_closure", "supplier": "Wiszelka Partners", "weeks": []}, "question"),
            ({"kind": "order_multiple", "supplier": "Wiszelka Partners", "units": 0}, "question"),
            ({"kind": "minimum_stock", "product": "Invented", "warehouse": None, "units": 12}, "question"),
            ({"kind": "minimum_stock", "product": "Ginger Shot 60 ml", "warehouse": "Berlin", "units": 12}, "question"),
            ({"kind": "spend_cap", "weeks": [1], "euros": -1, "excluded_categories": []}, "question"),
            ({"kind": "spend_cap", "weeks": [1], "euros": 100, "excluded_categories": ["Unknown"]}, "question"),
            ({"kind": "country_scope", "country": "Thailand"}, "data_gap"),
            ({"kind": "unknown"}, "decline"),
        ]
        for constraint, expected in cases:
            with self.subTest(constraint=constraint):
                output = {"type": "proposal", "text": "", "constraints": [constraint]}
                with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
                    with patch("interpreter._interpret_with_openai", return_value=output):
                        result = interpret_message("Planner message", DB)
                self.assertEqual(result["type"], expected)
                self.assertNotIn("change", result)
                if expected == "data_gap":
                    self.assertIn("Mekoralis Trading", result["text"])

    def test_incomplete_model_response_does_not_stage_a_proposal(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter.sleep"), patch("interpreter.urlopen", side_effect=[
                io.BytesIO(b'{"status":"incomplete"}'), io.BytesIO(b'{"status":"incomplete"}'),
            ]) as request:
                result = interpret_message("Planner message", DB)
        self.assertEqual(result["type"], "decline")
        self.assertNotIn("change", result)
        self.assertEqual(request.call_count, 2)

    def test_schedule_compiles_allowed_weeks_to_blocked_weeks(self):
        output = {"type": "proposal", "text": "", "constraints": [{
            "kind": "order_schedule", "supplier": "Brenkhof Produktion",
            "allowed_weeks": [1, 3, 5, 7, 9, 11, 13], "unless_stock_below_days": 10,
        }]}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Order every second week except if stock is low.", DB)
        self.assertEqual(result["change"]["rule"]["constraints"], [{
            "kind": "order_restriction",
            "scope": {"supplier_ids": [2], "weeks": [2, 4, 6, 8, 10, 12]},
            "parameters": {"unless_start_stock_below_days": 10},
        }])

    def test_budget_exclusion_resolves_to_product_ids(self):
        output = {"type": "proposal", "text": "", "constraints": [{
            "kind": "spend_cap", "euros": 90000, "weeks": [4, 1, 2, 3],
            "excluded_categories": ["drinks"],
        }]}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Limit spend excluding drinks.", DB)
        self.assertEqual(result["change"]["rule"]["constraints"], [{
            "kind": "aggregate_cap",
            "scope": {"weeks": [1, 2, 3, 4], "product_ids": [*range(1, 7), *range(13, 31)]},
            "parameters": {"measure": "spend", "limit": 90000},
        }])

    def test_calendar_closure_resolves_full_weeks_and_rejects_partial_week(self):
        closure = {
            "kind": "supplier_closure", "supplier": "Brenkhof Produktion", "weeks": [],
            "start_date": "2027-01-25", "end_date": "2027-02-07",
        }
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value={
                "type": "proposal", "text": "", "constraints": [closure],
            }):
                result = interpret_message("Read the supplier closure dates.", DB)
                self.assertEqual(result["change"]["rule"]["constraints"][0]["scope"], {
                    "supplier_ids": [2], "weeks": [4, 5],
                })
                closure["start_date"] = "2027-01-26"
                self.assertEqual(interpret_message("Read the supplier closure dates.", DB)["type"], "question")

    def test_pdf_attachment_extracts_policy_text(self):
        from interpreter.attachments import extract_attachment

        path = ROOT / "examples/documents/purchasing_policy_2027.pdf"
        attachment = extract_attachment(path.name, path.read_bytes())
        self.assertEqual(attachment["name"], path.name)
        text = attachment["text"].casefold()
        self.assertIn("pantry", text)
        self.assertIn("four weeks of demand", text)

    def test_invalid_pdf_fails_before_interpretation(self):
        from interpreter.attachments import extract_attachment

        with self.assertRaisesRegex(ValueError, "Unable to read PDF"):
            extract_attachment("policy.pdf", b"not a PDF")

    def test_csv_evidence_matches_only_approved_source_rows(self):
        from interpreter.attachments import extract_attachment

        path = ROOT / "examples/documents/minimum_stock_list.csv"
        attachment = extract_attachment(path.name, path.read_bytes())
        output = {"type": "proposal", "text": "", "constraints": [
            {"kind": "minimum_stock", "product": "Oat Drink 1 l", "warehouse": "Munich", "units": 400},
        ]}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output) as model:
                result = interpret_message("Read the approved minimums.", DB, attachments=[attachment])
        sent = model.call_args.args[1]["attachments"]
        self.assertEqual(sent, [{"name": path.name, "text": path.read_text()}])
        approved, = result["change"]["rule"]["semantic_rule"]["constraints"]
        self.assertEqual(approved["evidence"][0]["locator"], {"row": 3})

        output["constraints"].append({
            "kind": "minimum_stock", "product": "Shampoo 300 ml", "warehouse": "Hamburg", "units": 350,
        })
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Read the approved minimums.", DB, attachments=[attachment])
        self.assertEqual(result["type"], "question")
        self.assertNotIn("change", result)

    def test_country_clarification_resolves_corrections_and_both_targets(self):
        constraint = {
            "kind": "country_scope", "country": "Thailand", "quantifier": "any_supplier",
            "days": 45, "otherwise_days": 20,
            "country_corrections": [
                {"supplier": "Mekoralis Trading", "country": "Vietnam"},
                {"supplier": "Siamelle Naturals", "country": "Thailand"},
            ],
        }
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value={
                "type": "proposal", "constraints": [constraint],
            }):
                result = interpret_message("Yes, TH means Thailand.", DB)
        self.assertEqual(result["type"], "proposal")
        self.assertEqual({(c["supplier_id"], c["country"]) for c in result["corrections"]},
                         {(3, "Vietnam"), (4, "Thailand")})
        case = json.loads((ROOT / "examples/cases/ex-11.json").read_text())
        expected = [
            sorted({item[0] for item in rule["checks"][0]["items"]})
            for rule in case["turns"][1]["after_approval"]["rules"]
        ]
        actual = result["change"]["rule"]["constraints"]
        self.assertEqual([c["scope"]["product_ids"] for c in actual], expected)
        self.assertEqual([c["parameters"]["days"] for c in actual], [45, 20])

    def test_quantity_cap_keeps_resolved_group_membership(self):
        output = {"type": "proposal", "constraints": [{
            "kind": "quantity_cap", "supplier": "Lotavana Foods", "units": 3000,
            "product_group": "coconut products", "weeks": list(range(1, 14)),
            "products": ["Coconut Milk 400 ml", "Coconut Chips 100 g", "Coconut Water 500 ml"],
        }]}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Cap this quarter's coconut purchases.", DB)
        rule = result["change"]["rule"]
        self.assertEqual(rule["constraints"], [{
            "kind": "aggregate_cap",
            "scope": {"supplier_ids": [1], "product_ids": [1, 7, 14], "weeks": list(range(1, 14))},
            "parameters": {"measure": "quantity", "limit": 3000},
        }])
        self.assertIn("Coconut Water 500 ml", result["text"])

    def test_capacity_override_is_resolved_from_normal_capacity(self):
        output = {"type": "proposal", "constraints": [{
            "kind": "capacity_reduction", "warehouse": "Hamburg", "available_percent": 40,
            "weeks": [10, 7, 9, 8],
        }]}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Hamburg has 40% capacity during renovations.", DB)
        rule = result["change"]["rule"]
        self.assertEqual(rule["constraints"], [])
        self.assertEqual(rule["overrides"], [{
            "kind": "warehouse_capacity", "warehouse_id": 1,
            "weeks": [7, 8, 9, 10], "capacity_units": 34400,
        }])
        self.assertIn("40% of its normal 86,000-unit capacity", result["text"])

    def test_named_safety_stock_preserves_product_scope(self):
        output = {"type": "proposal", "operation": "add", "constraints": [{
            "kind": "safety_stock", "days": 20, "category": None, "warehouse": None,
            "products": ["Red Curry Paste 200 g", "Jasmine Rice 1 kg"],
        }]}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Keep safety stock on rice and curry paste.", DB)
        self.assertEqual(result["change"]["rule"]["constraints"], [{
            "kind": "safety_stock", "scope": {"product_ids": [13, 15], "warehouse_ids": [1, 2]},
            "parameters": {"days": 20},
        }])

    def test_rule_edits_reference_only_active_ids(self):
        active = [{"id": "R1", "semantic_rule": {"source_text": "Old closure.", "constraints": []}}]
        output = {"type": "proposal", "operation": "remove", "rule_id": "R1", "constraints": []}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("Remove the old closure.", DB, active_rules=active)
                self.assertEqual(result["change"], {"op": "remove", "rule_id": "R1"})
                self.assertEqual(interpret_message("Remove the old closure.", DB)["type"], "question")
                output.update(operation="replace", constraints=[{
                    "kind": "supplier_closure", "supplier": "Wiszelka Partners", "weeks": [6],
                }])
                result = interpret_message("Replace the old closure.", DB, active_rules=active)
                self.assertEqual(result["change"]["op"], "replace")
                self.assertEqual(result["change"]["rule_id"], "R1")

    def test_later_safety_stock_target_preserves_earlier_weeks(self):
        output = {"type": "proposal", "operation": "add", "constraints": [{
            "kind": "safety_stock", "category": "Snacks", "products": [], "warehouse": None,
            "days": 35, "weeks": [13, 8, 9, 10, 11, 12, 8],
        }]}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter._interpret_with_openai", return_value=output):
                result = interpret_message("From week 8 on, snacks need 35 days.", DB)
        self.assertEqual(result["change"]["op"], "add")
        self.assertEqual(result["change"]["rule"]["constraints"], [{
            "kind": "safety_stock",
            "scope": {"product_ids": list(range(1, 7)), "warehouse_ids": [1, 2], "weeks": list(range(8, 14))},
            "parameters": {"days": 35},
        }])

    def test_transient_api_failure_retries_the_same_message(self):
        good = proposal(30, "Drinks")
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter.sleep"), patch(
                "interpreter._interpret_with_openai", side_effect=[TimeoutError(), good],
            ) as request:
                result = interpret_message("Keep 30 days of safety stock for drinks.", DB)
        self.assertEqual(result["type"], "proposal")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[0], request.call_args_list[1])

    def test_country_followup_uses_compiler_controlled_response_schema(self):
        output = {
            "type": "proposal", "operation": "add", "text": "", "constraints": [{
                "kind": "country_scope", "country": "Thailand", "quantifier": "any_supplier",
                "days": 45, "otherwise_days": 20,
                "country_corrections": [{"supplier": "Mekoralis Trading", "country": "Vietnam"}],
            }],
        }
        response = {"status": "completed", "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(output)}]}
        ]}
        history = [{"planner": "Keep 45 days for products from Thailand and 20 otherwise.",
                    "assistant": "Which country is Mekoralis in?", "pending_kind": "country_scope"}]
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}):
            with patch("interpreter.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as send:
                result = interpret_message("Mekoralis Trading is in Vietnam.", DB, clarification=history)
        schema = json.loads(send.call_args.args[0].data)["text"]["format"]["schema"]
        fields = schema["properties"]
        self.assertEqual(fields["type"]["enum"], ["proposal"])
        self.assertEqual(fields["constraints"]["minItems"], 1)
        self.assertEqual(fields["constraints"]["maxItems"], 1)
        self.assertEqual(result["type"], "data_gap")
        self.assertEqual(result["pending_kind"], "country_scope")
        self.assertIn("Siamelle", result["text"])

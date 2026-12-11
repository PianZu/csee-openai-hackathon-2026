import unittest
from unittest.mock import patch

from service_skeleton import server


class PlanFallbackTests(unittest.TestCase):
    def test_cheaper_verified_plan_stays_pending_until_approval(self):
        state = server.State()
        state.rules = [{
            "id": "R2", "semantic_rule": {"source_text": "Close supplier."}, "constraints": [],
        }]
        state.plan = {"orders": [{"SupplierId": 1, "ProductId": 1, "WarehouseId": 1, "OrderWeek": 1, "Quantity": 100}], "cost": 200.0}
        state.interpreter = lambda *args, **kwargs: {
            "type": "proposal", "text": "Remove the closure.",
            "change": {"op": "remove", "rule_id": "R2"},
        }
        fresh = {"status": "FEASIBLE", "orders": [{"SupplierId": 1, "ProductId": 1, "WarehouseId": 1, "OrderWeek": 1, "Quantity": 200}], "cost": 300.0}
        with patch.object(server, "calculate_plan", return_value=fresh), patch.object(
            server.planner, "validate_existing_orders", return_value={"orders": state.plan["orders"], "cost": 200.0},
        ):
            reply = server.handle_message(state, "Remove the closure.", [])
        self.assertEqual(reply["type"], "proposal")
        self.assertIn("previous plan", reply["text"])
        self.assertEqual([rule["id"] for rule in state.rules], ["R2"])
        self.assertEqual(state.plan["cost"], 200.0)
        self.assertEqual(server.handle_approve(state)["orders"], [{"SupplierId": 1, "ProductId": 1, "WarehouseId": 1, "OrderWeek": 1, "Quantity": 100}])
        self.assertEqual(state.rules, [])

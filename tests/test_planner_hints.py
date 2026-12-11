import unittest
from pathlib import Path

from ortools.sat.python import cp_model

from planner.planner import build_model, hint_from_orders, load_data


class PlannerHintTests(unittest.TestCase):
    def test_previous_orders_guide_search_without_fixing_quantities(self):
        root = Path(__file__).resolve().parents[1]
        data = load_data(str(root / "data/db.sqlite"))
        model = build_model(data)
        key = next(iter(model.quantity))
        supplier, product, warehouse, week = key
        units = data.lanes[supplier, product]["min_order_quantity"]
        hint_from_orders(model, data, [{
            "SupplierId": supplier, "ProductId": product, "WarehouseId": warehouse,
            "OrderWeek": week, "Quantity": units,
        }])
        cp = model.cp_model
        hints = dict(zip(cp.proto.solution_hint.vars, cp.proto.solution_hint.values))
        self.assertEqual(len(hints), len(cp.proto.variables))
        self.assertEqual(hints[model.quantity[key].index], units)
        self.assertEqual(hints[model.line_ordered[key].index], 1)
        cp.add(model.quantity[key] == 0)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 5
        self.assertEqual(solver.solve(cp), cp_model.OPTIMAL)
        self.assertEqual(solver.value(model.quantity[key]), 0)

    def test_fixed_plan_validation_rechecks_constraints_and_cost(self):
        from planner.planner import validate_existing_orders

        root = Path(__file__).resolve().parents[1]
        data = load_data(str(root / "data/db.sqlite"))
        model = build_model(data)
        key = next(iter(model.quantity))
        supplier, product, warehouse, week = key
        units = data.lanes[supplier, product]["min_order_quantity"]
        orders = [{
            "SupplierId": supplier, "ProductId": product, "WarehouseId": warehouse,
            "OrderWeek": week, "Quantity": units,
        }]
        validated = validate_existing_orders(model, data, orders)
        self.assertEqual(validated["orders"], orders)
        self.assertGreater(validated["cost"], 0)

        restricted = build_model(data)
        restricted.cp_model.add(restricted.quantity[key] == 0)
        self.assertIsNone(validate_existing_orders(restricted, data, orders))

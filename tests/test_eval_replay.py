import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from eval_replay import replay_solver


class EvalReplayTests(unittest.TestCase):
    def test_replay_preserves_plan_metrics_and_ignores_semantic_provenance(self):
        plan = {"status": "FEASIBLE", "cost": 120.25, "lower_bound": 115, "seconds": 2.4, "orders": []}
        solve = Mock(return_value=plan)
        with TemporaryDirectory() as work, redirect_stdout(StringIO()) as output:
            database = Path(work) / "db"
            database.write_bytes(b"first snapshot")
            cache = Path(work) / "cache"
            cold = replay_solver(solve, database, cache, "solver-v1")
            warm = replay_solver(solve, database, cache, "solver-v1")
            self.assertEqual(cold([{"constraints": [], "id": "R1"}]), plan)
            self.assertEqual(warm([{"constraints": [], "id": "R2"}]), plan)
            self.assertEqual(solve.call_count, 1)
            hit = json.loads(output.getvalue().splitlines()[1])
            self.assertTrue(hit["hit"])
            self.assertEqual(hit["cost_eur"], 120.25)
            self.assertEqual(hit["original_solver_seconds"], 2.4)
            database.write_bytes(b"new snapshot")
            warm([{"constraints": []}])
            replay_solver(solve, database, cache, "solver-v2")([{"constraints": []}])
            self.assertEqual(solve.call_count, 3)

    def test_unknown_is_retried_and_feasibility_has_separate_cache_key(self):
        solve = Mock(side_effect=[{"status": "UNKNOWN"}, {"status": "INFEASIBLE"}, {"status": "OPTIMAL"}])
        with TemporaryDirectory() as work, redirect_stdout(StringIO()):
            database = Path(work) / "db"
            database.write_bytes(b"snapshot")
            replay = replay_solver(solve, database, Path(work) / "cache", "solver-v1")
            self.assertEqual(replay([], feasibility_only=True)["status"], "UNKNOWN")
            self.assertEqual(replay([], feasibility_only=True)["status"], "INFEASIBLE")
            self.assertEqual(replay([], feasibility_only=True)["status"], "INFEASIBLE")
            self.assertEqual(replay([])["status"], "OPTIMAL")
            self.assertEqual(solve.call_count, 3)

    def test_constraint_and_override_changes_miss(self):
        solve = Mock(return_value={"status": "INFEASIBLE"})
        with TemporaryDirectory() as work, redirect_stdout(StringIO()):
            database = Path(work) / "db"
            database.write_bytes(b"snapshot")
            replay = replay_solver(solve, database, Path(work) / "cache", "solver-v1")
            replay([{"constraints": [{"days": 25}]}])
            replay([{"constraints": [{"days": 30}]}])
            replay([{"constraints": [{"days": 30}], "overrides": [{"capacity": 100}]}])
            self.assertEqual(solve.call_count, 3)

    def test_optimization_cache_keys_include_previous_orders(self):
        solve = Mock(return_value={"status": "OPTIMAL"})
        with TemporaryDirectory() as work, redirect_stdout(StringIO()):
            database = Path(work) / "db"
            database.write_bytes(b"snapshot")
            replay = replay_solver(solve, database, Path(work) / "cache", "solver-v1")
            replay([], previous_orders=[{"Quantity": 100}])
            replay([], previous_orders=[{"Quantity": 100}])
            replay([], previous_orders=[{"Quantity": 200}])
            self.assertEqual(solve.call_count, 2)

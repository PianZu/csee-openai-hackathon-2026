"""Benchmark CP-SAT settings on the basic plan: time, cost, gap and reproducibility.

Run inside Docker with the final-test limits, for example:

    docker run --rm --cpus=4 --memory=6g -v "$PWD":/app -w /app agnes-bench \
        python scripts/bench_solver.py --workers 4 8 --time 10 30 60 --repeat 3
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

from ortools.sat.python import cp_model

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "planner"))
import planner  # noqa: E402  pylint: disable=wrong-import-position


def run_once(data: planner.Data, workers: int, deterministic_time: float) -> dict:
    """Build and solve the basic model once with the given settings."""
    started = time.perf_counter()
    model = planner.build_model(data)
    model.cp_model.minimize(sum(model.cost_terms))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = 1
    solver.parameters.interleave_search = True
    solver.parameters.max_deterministic_time = deterministic_time
    status = solver.solve(model.cp_model)
    orders = sorted(
        (key, solver.value(variable)) for key, variable in model.quantity.items() if solver.value(variable) > 0
    )
    digest = hashlib.sha256(json.dumps(orders).encode()).hexdigest()[:12]
    return {
        "workers": workers,
        "det_time": deterministic_time,
        "status": solver.status_name(status),
        "cost": round(solver.objective_value / planner.MONEY_SCALE, 2),
        "bound": round(solver.best_objective_bound / planner.MONEY_SCALE, 2),
        "solver_s": round(solver.wall_time, 1),
        "total_s": round(time.perf_counter() - started, 1),
        "plan": digest,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/db.sqlite")
    parser.add_argument("--workers", type=int, nargs="+", default=[4, 8])
    parser.add_argument("--time", type=float, nargs="+", default=[10.0, 30.0, 60.0])
    parser.add_argument("--repeat", type=int, default=2)
    arguments = parser.parse_args()
    data = planner.load_data(arguments.db)
    for workers in arguments.workers:
        for deterministic_time in arguments.time:
            for _ in range(arguments.repeat):
                print(json.dumps(run_once(data, workers, deterministic_time)), flush=True)


if __name__ == "__main__":
    main()

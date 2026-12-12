"""Solve every golden turn and score it with the checker, as the final test would.

    python -m scripts.solve_golden --workers 4 --time 30 [--case ex-05]
"""

import argparse
import json
import time

from app.planning import model as plan_model
from tests_core import golden_rules, test_golden


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--time", type=float, default=30.0)
    parser.add_argument("--case", action="append")
    parser.add_argument("--refine-gap", type=float, default=None, help="Relative gap that triggers a refine solve")
    arguments = parser.parse_args()
    settings = plan_model.SolverSettings(arguments.workers, arguments.time)
    basic = test_golden.engine.solve(test_golden.compile_turn({}), plan_model.SolverSettings(arguments.workers, 60.0))
    hint = basic.result.orders
    print(json.dumps({"basic": basic.result.objective, "s": basic.result.seconds}), flush=True)
    for case_id, turns in golden_rules.GOLDEN.items():
        if arguments.case and case_id not in arguments.case:
            continue
        for index, rules in enumerate(turns):
            if rules is None:
                continue
            expected = test_golden.CASES[case_id]["turns"][index]["after_approval"]
            started = time.perf_counter()
            program = test_golden.compile_turn(rules)
            outcome = test_golden.engine.solve(
                program, settings, hint, refine_gap=arguments.refine_gap, refine_budget=150.0
            )
            if outcome.result.has_plan:
                verdict = test_golden.dataset.checker.check_plan(
                    test_golden.DATA, outcome.result.orders, expected["rules"], expected.get("data_changes")
                )
                gap = verdict["cost"] / expected["reference_cost"] - 1
                summary = {
                    "valid": verdict["valid"],
                    "obeyed": verdict["all_rules_obeyed"],
                    "cost": round(verdict["cost"], 2),
                    "ref": expected["reference_cost"],
                    "gap_pct": round(gap * 100, 2),
                    "self_ok": outcome.ok,
                }
            else:
                summary = {"status": outcome.result.status}
            summary.update({"case": case_id, "turn": index, "s": round(time.perf_counter() - started, 1)})
            print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()

"""Experiment: does the approved plan help as a hint on the late turns of ex-16?

Solves ex-16 turn by turn with today's flow (the approved plan of each turn is today's result), and on
the chosen turns also tries:
  b) the refine solve hinted with the approved plan instead of the basic plan;
  c) the approved plan as a direct candidate (cost if it obeys all rules);
  d) the first solve hinted with the approved plan.

    python -m scripts.exp_cost_gap [--turns 7 8 9] [--case ex-16]
    python -m scripts.exp_cost_gap --chain   # the current engine flow; prints cost gap and plan hash per turn
"""

import argparse
import dataclasses
import hashlib
import json
import time

from app.planning import model as plan_model
from app.rules import engine
from tests_core import golden_rules, test_golden


def _check(program: engine.Program, expected: dict, orders: list[dict]) -> tuple[bool, float]:
    verdict = test_golden.dataset.checker.check_plan(
        test_golden.DATA, orders, expected["rules"], expected.get("data_changes") or None
    )
    return verdict["valid"] and verdict["all_rules_obeyed"], verdict["cost"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="ex-16")
    parser.add_argument("--turns", type=int, nargs="*", default=[7, 8, 9])
    parser.add_argument("--time", type=float, default=40.0)
    parser.add_argument("--budget", type=float, default=150.0)
    parser.add_argument("--chain", action="store_true")
    args = parser.parse_args()
    settings = plan_model.SolverSettings(4, args.time, max_seconds=150.0)
    basic = engine.solve(test_golden.compile_turn({}), plan_model.SolverSettings(4, 60.0, max_seconds=150.0))
    basic_orders = basic.result.orders
    approved = basic_orders
    if args.chain:
        _chain(args, settings, basic_orders)
        return
    for index, rules in enumerate(golden_rules.GOLDEN[args.case]):
        if rules is None:
            continue
        expected = test_golden.CASES[args.case]["turns"][index]["after_approval"]
        reference = expected["reference_cost"]
        program = test_golden.compile_turn(rules)
        started = time.perf_counter()
        today = engine.solve(program, settings, basic_orders, refine_gap=0.01, refine_budget=args.budget)
        row = {"turn": index, "a_today": round(today.check["cost"] / reference - 1, 4),
               "a_s": round(time.perf_counter() - started, 1)}
        if index in args.turns:
            ok, cost = _check(program, expected, approved)
            row["c_approved_direct"] = round(cost / reference - 1, 4) if ok else None
            refine = dataclasses.replace(settings, deterministic_time=settings.deterministic_time * engine.REFINE_FACTOR,
                                         max_seconds=args.budget)
            started = time.perf_counter()
            first = plan_model.PlanModel(program.data, program.parts()).solve(settings, basic_orders)
            second = plan_model.PlanModel(program.data, program.parts()).solve(refine, approved)
            best = min((r for r in (first, second) if r.has_plan), key=lambda r: r.objective)
            ok, cost = _check(program, expected, best.orders)
            row["b_refine_approved"] = round(cost / reference - 1, 4) if ok else "INVALID"
            row["b_s"] = round(time.perf_counter() - started, 1)
            started = time.perf_counter()
            first = plan_model.PlanModel(program.data, program.parts()).solve(settings, approved)
            ok, cost = _check(program, expected, first.orders)
            row["d_first_approved"] = round(cost / reference - 1, 4) if ok else "INVALID"
            row["d_gap"] = round(engine._relative_gap(first), 4)  # pylint: disable=protected-access
            row["d_s"] = round(time.perf_counter() - started, 1)
        print(json.dumps(row), flush=True)
        approved = today.result.orders


def _chain(args, settings: plan_model.SolverSettings, basic_orders: list[dict]) -> None:
    approved = basic_orders
    for index, rules in enumerate(golden_rules.GOLDEN[args.case]):
        if rules is None:
            continue
        expected = test_golden.CASES[args.case]["turns"][index]["after_approval"]
        program = test_golden.compile_turn(rules)
        started = time.perf_counter()
        outcome = engine.solve(program, settings, basic_orders, refine_gap=0.01, refine_budget=args.budget,
                               approved=approved)
        ok, cost = _check(program, expected, outcome.result.orders)
        digest = hashlib.sha256(json.dumps(outcome.result.orders, sort_keys=True).encode()).hexdigest()[:12]
        print(json.dumps({"turn": index, "ok": ok, "gap": round(cost / expected["reference_cost"] - 1, 4),
                          "s": round(time.perf_counter() - started, 1), "plan": digest}), flush=True)
        approved = outcome.result.orders


if __name__ == "__main__":
    main()

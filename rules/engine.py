"""Solve the purchase plan for a set of rules, with a status that tells a found plan from no plan.

Same solver settings as planner.solve (fixed workers, seed and deterministic time), so the same rules and
the same data always give the same plan.
"""

from ortools.sat.python import cp_model

import planner
from rules import registry


def solve(
    data, rules: list[dict], deterministic_time: float = 60.0, hint: list[dict] | None = None,
    repair_hint: bool = False,
) -> dict:
    """{status: feasible | infeasible | unknown, orders, cost, lower_bound, seconds}.

    unknown: the time ran out before a plan was found (treated like "no plan" by the caller).
    hint: a plan to start the search from. The same rules, data and hint always give the same plan.
    repair_hint: let CP-SAT repair a hint that breaks the new rules, instead of searching from scratch.
    Measured on the golden rules with the basic plan as hint, 4 CPUs: budget 30 takes about 90 s instead of
    150 s for budget 60 without repair, and stays within 1% of the reference except ex-06 and ex-16 (< 2.6%).
    """
    planning_data = registry.apply_data_changes(data, rules)
    model = planner.build_model(planning_data)
    registry.apply_all(model, planning_data, rules)
    model.cp_model.minimize(sum(model.cost_terms))
    if hint is not None:
        hinted = {(o["SupplierId"], o["ProductId"], o["WarehouseId"], o["OrderWeek"]): o["Quantity"] for o in hint}
        placed = {(key[0], key[2], key[3]) for key, quantity in hinted.items() if quantity > 0}
        for key, variable in model.quantity.items():
            model.cp_model.add_hint(variable, hinted.get(key, 0))
            model.cp_model.add_hint(model.line_ordered[key], 1 if hinted.get(key, 0) > 0 else 0)
        for key, variable in model.order_placed.items():
            model.cp_model.add_hint(variable, 1 if key in placed else 0)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 8
    solver.parameters.random_seed = 1
    solver.parameters.interleave_search = True
    solver.parameters.max_deterministic_time = deterministic_time
    solver.parameters.repair_hint = repair_hint and hint is not None
    status = solver.solve(model.cp_model)
    result = {"seconds": round(solver.wall_time, 1), "solver_status": solver.status_name(status)}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        result |= {
            "status": "feasible",
            "cost": solver.objective_value / planner.MONEY_SCALE,
            "lower_bound": solver.best_objective_bound / planner.MONEY_SCALE,
            "orders": [
                {"SupplierId": k[0], "ProductId": k[1], "WarehouseId": k[2], "OrderWeek": k[3], "Quantity": solver.value(v)}
                for k, v in sorted(model.quantity.items()) if solver.value(v) > 0
            ],
        }
    else:
        result["status"] = "infeasible" if status == cp_model.INFEASIBLE else "unknown"
    return result

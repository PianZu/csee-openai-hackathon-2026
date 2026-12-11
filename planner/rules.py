"""Compile structured rule constraints into the starter planning model."""

import math

from planner import MONEY_SCALE


def apply_rules(model, data, rules):
    cp = model.cp_model
    horizon_days = 7 * len(data.weeks)
    for rule in rules:
        for constraint in rule["constraints"]:
            kind = constraint["kind"]
            scope = constraint["scope"]
            params = constraint["parameters"]
            weeks = scope.get("weeks", data.weeks)
            if kind in {"safety_stock", "minimum_stock", "maximum_stock"}:
                for pid in scope["product_ids"]:
                    for wid in scope["warehouse_ids"]:
                        demand = sum(data.demand[pid, wid, week] for week in data.weeks)
                        arrivals = {
                            week: [
                                model.line_ordered[sid, pid, wid, week - lane["lead_time_weeks"]]
                                for (sid, product), lane in data.lanes.items()
                                if product == pid and
                                (sid, pid, wid, week - lane["lead_time_weeks"]) in model.line_ordered
                            ]
                            for week in data.weeks
                        }
                        if kind == "maximum_stock":
                            upper = params["days"] * demand // horizon_days
                            for week in weeks:
                                for line in arrivals[week]:
                                    cp.add(model.start_stock[pid, wid, week] <= upper).only_enforce_if(line)
                        else:
                            first = next((week for week, lines in arrivals.items() if lines), None)
                            if first is None:
                                continue
                            lower = params["units"] if kind == "minimum_stock" else (
                                params["days"] * demand + horizon_days - 1
                            ) // horizon_days
                            for week in weeks:
                                if week >= first:
                                    cp.add(model.end_stock[pid, wid, week] >= lower)
                continue

            spend = []
            for (sid, pid, wid, week), quantity in model.quantity.items():
                if (week not in weeks or sid not in scope.get("supplier_ids", data.suppliers)
                        or pid not in scope.get("product_ids", data.products)):
                    continue
                if kind == "supplier_closure":
                    cp.add(quantity == 0)
                elif kind == "order_multiple":
                    cp.add_modulo_equality(0, quantity, params["units"])
                elif kind == "order_restriction":
                    demand = sum(data.demand[pid, wid, w] for w in data.weeks)
                    threshold = (params["unless_start_stock_below_days"] * demand + horizon_days - 1) // horizon_days
                    cp.add(model.start_stock[pid, wid, week] < threshold).only_enforce_if(
                        model.line_ordered[sid, pid, wid, week]
                    )
                elif kind == "aggregate_cap":
                    spend.append(round(data.lanes[sid, pid]["price"] * MONEY_SCALE) * quantity)
                else:
                    raise ValueError(f"Unsupported constraint kind: {kind}")
            if kind == "aggregate_cap":
                cp.add(sum(spend) <= math.floor(params["limit"] * MONEY_SCALE))

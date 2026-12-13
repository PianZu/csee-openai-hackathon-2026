"""CP-SAT model of the purchase plan with checker-format checks as constraints.

The basic model mirrors ``planner/planner.py``. On top of it, every check type of
``tests/checker.py`` has one generic translation into constraints, so a rule only has to
produce checks (and data changes or extra costs). No code is specific to one rule.
"""

import dataclasses
import logging
import math
import time
from collections import defaultdict
from fractions import Fraction

from ortools.sat.python import cp_model

from app import dataset

LOGGER = logging.getLogger(__name__)

MONEY_SCALE = 1000
REMAINING_STOCK_VALUE = 0.8
ORDER_HORIZON_WEEKS = 22


@dataclasses.dataclass
class RuleParts:
    """What one active rule adds to the plan."""

    rule_id: str
    checks: list[dict] = dataclasses.field(default_factory=list)
    extra_costs: list[dict] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class SolverSettings:
    """Settings that make a solve reproducible: fixed workers, seed and deterministic time."""

    workers: int = 4
    deterministic_time: float = 30.0
    # Safety net only: a solve that hits this wall-clock limit may not be reproducible.
    max_seconds: float = 200.0
    # Stop at the first plan that obeys all constraints (used to test feasibility only).
    first_solution: bool = False


@dataclasses.dataclass
class SolveResult:
    """The outcome of one solve."""

    status: str
    orders: list[dict]
    objective: float | None
    bound: float | None
    seconds: float

    @property
    def has_plan(self) -> bool:
        return self.status in ("OPTIMAL", "FEASIBLE")


class UnsupportedCheckError(ValueError):
    """A check type that the model cannot translate."""


def _scale_for(values: list[float]) -> int:
    """Return the smallest power of ten that makes all values whole numbers (at most 10^6)."""
    for exponent in range(7):
        scale = 10**exponent
        if all(abs(value * scale - round(value * scale)) < 1e-6 for value in values):
            return scale
    return 10**6


def _matches(key: tuple, filters: list) -> bool:
    return all(allowed is None or key[index] in allowed for index, allowed in enumerate(filters))


class PlanModel:
    """The CP-SAT model for one set of data, checks and extra costs."""

    def __init__(self, data: dict, parts: list[RuleParts]):
        self.data = data
        self.model = cp_model.CpModel()
        self.quantity: dict[tuple, cp_model.IntVar] = {}
        self.line_ordered: dict[tuple, cp_model.IntVar] = {}
        self.order_placed: dict[tuple, cp_model.IntVar] = {}
        self.start_stock: dict[tuple, cp_model.LinearExprT] = {}
        self.end_stock: dict[tuple, cp_model.IntVar] = {}
        self.lost_sales: dict[tuple, cp_model.IntVar] = {}
        self.cost_terms: list = []
        self.penalty_terms: list = []
        self.extra_terms: list = []
        self.largest: dict[tuple, int] = {}
        self._cost_limits: list[float] = []
        self._multiples = [check for part in parts for check in part.checks if check["type"] == "multiple"]
        self._build_basic()
        for part in parts:
            for check in part.checks:
                self.add_check(check, part.rule_id)
            for extra in part.extra_costs:
                self.add_extra_cost(extra, part.rule_id)

    # Basic model -------------------------------------------------------------------------

    def _build_basic(self) -> None:
        data, model = self.data, self.model
        weeks = data["weeks"]
        last_week = weeks[-1]
        for (supplier_id, product_id), lane in sorted(data["lanes"].items()):
            if lane["lead_time_weeks"] is None:
                continue
            for warehouse_id in sorted(data["warehouses"]):
                average = dataset.demand_total(data, product_id, warehouse_id) / len(weeks)
                base_largest = math.ceil(average * ORDER_HORIZON_WEEKS) + lane["min_order_quantity"]
                for week in weeks:
                    largest_order = base_largest
                    if week + lane["lead_time_weeks"] > last_week:
                        continue
                    key = (supplier_id, product_id, warehouse_id, week)
                    largest_order = self._round_up_to_multiples(key, largest_order)
                    quantity = model.new_int_var(0, largest_order, f"q{key}")
                    ordered = model.new_bool_var(f"lo{key}")
                    model.add(quantity >= lane["min_order_quantity"] * ordered)
                    model.add(quantity <= largest_order * ordered)
                    order_key = (supplier_id, warehouse_id, week)
                    if order_key not in self.order_placed:
                        self.order_placed[order_key] = model.new_bool_var(f"op{order_key}")
                    model.add(ordered <= self.order_placed[order_key])
                    self.quantity[key] = quantity
                    self.largest[key] = largest_order
                    self.line_ordered[key] = ordered
                    price = dataset.price_in_week(lane, week)
                    self.cost_terms.append(round(price * MONEY_SCALE) * quantity)

        arrivals = defaultdict(list)
        for (supplier_id, product_id, warehouse_id, week), quantity in self.quantity.items():
            lead = data["lanes"][supplier_id, product_id]["lead_time_weeks"]
            arrivals[product_id, warehouse_id, week + lead].append(quantity)

        for product_id in sorted(data["products"]):
            for warehouse_id, warehouse in sorted(data["warehouses"].items()):
                top = max(dataset.capacity_in_week(warehouse, week) for week in weeks)
                previous = data["stock"].get((product_id, warehouse_id), 0)
                for week in weeks:
                    key = (product_id, warehouse_id, week)
                    demand = data["demand"].get(key, 0)
                    end = model.new_int_var(0, top, f"es{key}")
                    lost = model.new_int_var(0, demand, f"ls{key}")
                    start = previous + data["open_arrivals"].get(key, 0) + sum(arrivals.get(key, []))
                    model.add(end == start - demand + lost)
                    # Sales are lost only when the stock is empty, as in the checker's simulation.
                    empty = model.new_bool_var(f"empty{key}")
                    model.add(lost <= demand * empty)
                    model.add(end == 0).only_enforce_if(empty)
                    self.start_stock[key], self.end_stock[key], self.lost_sales[key] = start, end, lost
                    previous = end

        for warehouse_id, warehouse in sorted(data["warehouses"].items()):
            for week in weeks:
                model.add(
                    sum(self.end_stock[product_id, warehouse_id, week] for product_id in data["products"])
                    <= dataset.capacity_in_week(warehouse, week)
                )

        self.cost_terms += [
            round(data["suppliers"][key[0]]["order_cost"] * MONEY_SCALE) * variable
            for key, variable in self.order_placed.items()
        ]
        self.cost_terms += [
            round(data["products"][key[0]]["storage_cost"] * MONEY_SCALE) * variable
            for key, variable in self.end_stock.items()
        ]
        self.cost_terms += [
            round(data["products"][key[0]]["shortage_cost"] * MONEY_SCALE) * variable
            for key, variable in self.lost_sales.items()
        ]
        for product_id in sorted(data["products"]):
            prices = [
                dataset.price_in_week(lane, last_week)
                for (_, lane_product_id), lane in data["lanes"].items()
                if lane_product_id == product_id
            ]
            if not prices:
                continue
            value = round(REMAINING_STOCK_VALUE * min(prices) * MONEY_SCALE)
            for warehouse_id in data["warehouses"]:
                self.cost_terms.append(-value * self.end_stock[product_id, warehouse_id, last_week])

    def _round_up_to_multiples(self, key: tuple, largest_order: int) -> int:
        """Raise the largest order so that at least one non-zero multiple fits."""
        for check in self._multiples:
            filters = [check.get("suppliers"), check.get("products"), check.get("warehouses"), check.get("weeks")]
            if _matches(key, filters):
                step = int(check["multiple"])
                largest_order = step * math.ceil(largest_order / step)
        return largest_order

    # Checks ------------------------------------------------------------------------------

    def _selected(self, check: dict) -> dict[tuple, cp_model.IntVar]:
        filters = [check.get("suppliers"), check.get("products"), check.get("warehouses"), check.get("weeks")]
        return {key: variable for key, variable in self.quantity.items() if _matches(key, filters)}

    def add_check(self, check: dict, tag: str = "") -> None:
        """Add one checker-format check as constraints."""
        handler = getattr(self, f"_check_{check['type']}", None)
        if handler is None:
            raise UnsupportedCheckError(f"Unknown check type {check['type']!r}")
        handler(check, tag)

    def _check_end_stock_min(self, check: dict, _tag: str) -> None:
        for product_id, warehouse_id, week, units in check["items"]:
            self.model.add(self.end_stock[product_id, warehouse_id, week] >= units)

    def _check_start_stock_min(self, check: dict, _tag: str) -> None:
        for product_id, warehouse_id, week, units in check["items"]:
            self.model.add(self.start_stock[product_id, warehouse_id, week] >= units)

    def _check_lost_sales_max(self, check: dict, _tag: str) -> None:
        filters = [check.get("products"), check.get("warehouses"), check.get("weeks")]
        selected = [variable for key, variable in self.lost_sales.items() if _matches(key, filters)]
        self.model.add(sum(selected) <= math.floor(check["value"]))

    def _check_start_stock_max_on_arrival(self, check: dict, _tag: str) -> None:
        arriving = defaultdict(list)
        for (supplier_id, product_id, warehouse_id, week), ordered in self.line_ordered.items():
            lead = self.data["lanes"][supplier_id, product_id]["lead_time_weeks"]
            arriving[product_id, warehouse_id, week + lead].append(ordered)
        for product_id, warehouse_id, week, units in check["items"]:
            for ordered in arriving.get((product_id, warehouse_id, week), []):
                self.model.add(self.start_stock[product_id, warehouse_id, week] <= units).only_enforce_if(ordered)

    def _check_line_max(self, check: dict, tag: str) -> None:
        for supplier_id, product_id, warehouse_id, week, maximum, unless_below in check["items"]:
            quantity = self.quantity.get((supplier_id, product_id, warehouse_id, week))
            if quantity is None:
                continue
            if unless_below is None:
                self.model.add(quantity <= maximum)
                continue
            exception = self.model.new_bool_var(f"unless_{tag}_{supplier_id}_{product_id}_{warehouse_id}_{week}")
            self.model.add(self.start_stock[product_id, warehouse_id, week] <= unless_below - 1).only_enforce_if(
                exception
            )
            self.model.add(quantity <= maximum).only_enforce_if(exception.Not())

    def _check_sum(self, check: dict, tag: str) -> None:
        selected = self._selected(check)
        measure, operator, value = check["measure"], check["op"], check["value"]
        if measure == "quantity":
            scale, total = 1, sum(selected.values())
        elif measure == "spend":
            prices = {
                key: dataset.price_in_week(self.data["lanes"][key[0], key[1]], key[3]) for key in selected
            }
            scale = _scale_for([*prices.values(), value])
            total = sum(round(prices[key] * scale) * variable for key, variable in selected.items())
        elif measure == "orders":
            scale = 1
            groups = defaultdict(list)
            for key in selected:
                groups[key[0], key[2], key[3]].append(self.line_ordered[key])
            indicators = []
            for group_key, members in sorted(groups.items()):
                indicator = self.model.new_bool_var(f"orders_{tag}_{group_key}")
                for ordered in members:
                    self.model.add(indicator >= ordered)
                self.model.add(indicator <= sum(members))
                indicators.append(indicator)
            total = sum(indicators)
        else:
            raise UnsupportedCheckError(f"Unknown sum measure {measure!r}")
        limit = Fraction(value).limit_denominator(10**6) * scale
        bound = math.floor(limit) if operator == "<=" else math.ceil(limit)
        penalty = check.get("penalty")
        if penalty is None:
            if operator == "<=":
                self.model.add(total <= bound)
            else:
                self.model.add(total >= bound)
            return
        # A soft limit: the gap costs ``penalty`` per unit of the measure.
        # The slack counts whole units of the measure, so a gap is rounded up to the next unit.
        slack = self.model.new_int_var(0, 10**9, f"slack_{tag}_{len(self.penalty_terms)}")
        if operator == "<=":
            self.model.add(total - scale * slack <= bound)
        else:
            self.model.add(total + scale * slack >= bound)
        self.penalty_terms.append(round(penalty * MONEY_SCALE) * slack)

    def _check_order_size_min(self, check: dict, _tag: str) -> None:
        selected = self._selected(check)
        groups = defaultdict(list)
        for key in selected:
            groups[key[0], key[2], key[3]].append(key)
        for keys in groups.values():
            total = sum(selected[key] for key in keys)
            for key in keys:
                self.model.add(total >= math.ceil(check["value"])).only_enforce_if(self.line_ordered[key])

    def _check_stock_value_max(self, check: dict, _tag: str) -> None:
        unit_values = {int(product_id): value for product_id, value in check["unit_values"].items()}
        for warehouse_id, week, maximum in check["items"]:
            scale = _scale_for([*unit_values.values(), maximum])
            total = sum(
                round(value * scale) * self.end_stock[product_id, warehouse_id, week]
                for product_id, value in unit_values.items()
            )
            self.model.add(total <= math.floor(Fraction(maximum).limit_denominator(10**6) * scale))

    def _check_cost_max(self, check: dict, _tag: str) -> None:
        self._cost_limits.append(check["value"])

    def _check_warehouse_end_stock_min(self, check: dict, _tag: str) -> None:
        products = check.get("products") or sorted(self.data["products"])
        for warehouse_id, week, units in check["items"]:
            self.model.add(sum(self.end_stock[product_id, warehouse_id, week] for product_id in products) >= units)

    def _check_multiple(self, check: dict, tag: str) -> None:
        step = int(check["multiple"])
        for key, quantity in self._selected(check).items():
            upper = self.largest[key] // step
            factor = self.model.new_int_var(0, upper, f"mult_{tag}_{key}")
            self.model.add(quantity == step * factor)

    # Extra costs -------------------------------------------------------------------------

    def add_extra_cost(self, extra: dict, tag: str) -> None:
        """Add a cost that the data does not contain, for example a fee per order."""
        selected = self._selected(extra)
        amount = round(extra["amount"] * MONEY_SCALE)
        per = extra["per"]
        if per == "unit":
            self.extra_terms += [amount * variable for variable in selected.values()]
        elif per == "line":
            self.extra_terms += [amount * self.line_ordered[key] for key in selected]
        elif per == "order":
            groups = defaultdict(list)
            for key in selected:
                groups[key[0], key[2], key[3]].append(self.line_ordered[key])
            for group_key, members in sorted(groups.items()):
                indicator = self.model.new_bool_var(f"extra_{tag}_{group_key}")
                for ordered in members:
                    self.model.add(indicator >= ordered)
                self.extra_terms.append(amount * indicator)
        else:
            raise UnsupportedCheckError(f"Unknown extra cost basis {per!r}")

    # Solve -------------------------------------------------------------------------------

    def solve(self, settings: SolverSettings, hint: list[dict] | None = None) -> SolveResult:
        """Minimise the total cost and return the plan."""
        checker_cost = sum(self.cost_terms) + sum(self.penalty_terms)
        for limit in self._cost_limits:
            self.model.add(checker_cost <= math.floor(limit * MONEY_SCALE))
        self.model.minimize(checker_cost + sum(self.extra_terms))
        if hint:
            planned = {(o["SupplierId"], o["ProductId"], o["WarehouseId"], o["OrderWeek"]): o["Quantity"] for o in hint}
            for key, variable in self.quantity.items():
                self.model.add_hint(variable, planned.get(key, 0))
        solver = cp_model.CpSolver()
        solver.parameters.num_workers = settings.workers
        solver.parameters.random_seed = 1
        solver.parameters.interleave_search = True
        solver.parameters.max_deterministic_time = settings.deterministic_time
        solver.parameters.max_time_in_seconds = settings.max_seconds
        solver.parameters.stop_after_first_solution = settings.first_solution
        started = time.perf_counter()
        status = solver.solve(self.model)
        seconds = round(time.perf_counter() - started, 1)
        name = solver.status_name(status)
        stopped_early = solver.deterministic_time < 0.95 * settings.deterministic_time
        if name in ("FEASIBLE", "UNKNOWN") and not settings.first_solution and stopped_early:
            LOGGER.warning(
                "Solve stopped by the wall-clock limit (%.0f s) after deterministic time %.1f of %.1f: "
                "this result may depend on the machine speed.",
                settings.max_seconds,
                solver.deterministic_time,
                settings.deterministic_time,
            )
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return SolveResult(name, [], None, None, seconds)
        orders = [
            {
                "SupplierId": key[0],
                "ProductId": key[1],
                "WarehouseId": key[2],
                "OrderWeek": key[3],
                "Quantity": int(solver.value(variable)),
            }
            for key, variable in sorted(self.quantity.items())
            if solver.value(variable) > 0
        ]
        return SolveResult(
            name, orders, solver.objective_value / MONEY_SCALE, solver.best_objective_bound / MONEY_SCALE, seconds
        )

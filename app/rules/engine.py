"""Compile a list of rules into one planning problem and solve it.

Order of compilation (fixed, so results are reproducible):
1. data facts (a corrected supplier country or product shelf life), which change how names resolve
   and the values that other rules read,
2. data changes, each against the data with the earlier changes applied,
3. constraint kinds, against the final data.
"""

import dataclasses
import time

from app import dataset
from app.planning import model as plan_model
from app.rules import kinds, resolve, schema

REFINE_FACTOR = 2.0
# A refine solve with less wall-clock time than this is skipped.
MIN_REFINE_SECONDS = 1.0


@dataclasses.dataclass
class Program:
    """Everything the solver and the checker need for a set of rules."""

    base_data: dict
    data: dict
    data_changes: dict[str, list[dict]]
    supplier_countries: dict[int, str]
    compiled: dict[str, kinds.Compiled]
    order: list[str]

    def parts(self) -> list[plan_model.RuleParts]:
        return [
            plan_model.RuleParts(rule_id, self.compiled[rule_id].checks, self.compiled[rule_id].extra_costs)
            for rule_id in self.order
        ]

    def checker_rules(self, rule_ids: list[str] | None = None) -> list[dict]:
        """Return the rules in the checker's format ({"rule", "checks"})."""
        rules = []
        for rule_id in rule_ids or self.order:
            checks = [check for check in self.compiled[rule_id].checks if check["type"] not in kinds.OWN_CHECK_TYPES]
            if checks:
                rules.append({"rule": rule_id, "description": "", "checks": checks})
        return rules

    def check_plan(self, orders: list[dict]) -> dict:
        """Check a plan with the final test's checker, then the checks the checker does not know."""
        check = dataset.checker.check_plan(self.base_data, orders, self.checker_rules(), self.data_changes or None)
        own = {
            rule_id: [c for c in self.compiled[rule_id].checks if c["type"] in kinds.OWN_CHECK_TYPES]
            for rule_id in self.order
        }
        if not any(own.values()):
            return check
        lines, _ = dataset.checker.read_orders(self.data, orders)
        simulation = dataset.checker.simulate(self.data, lines)
        for rule_id, checks in own.items():
            if not checks:
                continue
            violations = [text for c in checks for text in _own_violations(self.data, simulation, c)]
            result = check["rules"].setdefault(rule_id, {"obeyed": True, "violation_count": 0, "violations": []})
            result["obeyed"] = result["obeyed"] and not violations
            result["violation_count"] += len(violations)
            result["violations"] = (result["violations"] + violations)[:10]
        check["all_rules_obeyed"] = all(result["obeyed"] for result in check["rules"].values())
        return check

    def issues(self, rule_id: str) -> list[resolve.Issue]:
        return self.compiled[rule_id].issues


def _own_violations(data: dict, simulation: dict, check: dict) -> list[str]:
    """Violations of a check the checker does not know, against the checker's own simulation."""
    if check["type"] != kinds.WAREHOUSE_STOCK_MIN:
        raise ValueError(f"Unknown own check type {check['type']!r}")
    products = check.get("products") or sorted(data["products"])
    violations = []
    for warehouse_id, week, units in check["items"]:
        total = sum(simulation["end_stock"][product_id, warehouse_id, week] for product_id in products)
        if total < units:
            name = data["warehouses"][warehouse_id]["name"]
            violations.append(f"{name} holds {total:,} units at the end of week {week}, below the minimum {units:,}.")
    return violations


class CompileError(Exception):
    """A rule cannot be compiled; carries the rule ID and the reason."""

    def __init__(self, rule_id: str, reason: Exception):
        super().__init__(f"{rule_id}: {reason}")
        self.rule_id = rule_id
        self.reason = reason


def compile_rules(base_data: dict, rules: list[tuple[str, schema.Rule]], audit_findings: list | None = None) -> Program:
    """Compile rules into a Program. Raises CompileError for the first rule that fails."""
    compiled: dict[str, kinds.Compiled] = {}
    supplier_countries: dict[int, str] = {}

    def run(rule_id: str, rule: schema.Rule, kind: kinds.Kind, data: dict) -> kinds.Compiled:
        resolver = resolve.Resolver(data, supplier_countries, audit_findings)
        try:
            return kind.compile(rule, resolver)
        except (kinds.RuleValueError, resolve.ResolveError, ValueError) as error:
            raise CompileError(rule_id, error) from error

    shelf_life: dict[int, int] = {}
    registered = [(rule_id, rule, kinds.get(rule.kind)) for rule_id, rule in rules]
    for rule_id, rule, kind in registered:
        if kind.phase is kinds.CompilationPhase.FACT:
            compiled[rule_id] = run(rule_id, rule, kind, base_data)
            supplier_countries.update(compiled[rule_id].supplier_countries)
            shelf_life.update(compiled[rule_id].product_shelf_life)
    if shelf_life:
        products = dict(base_data["products"])
        for product_id, days in shelf_life.items():
            products[product_id] = {**products[product_id], "shelf_life_days": days}
        base_data = {**base_data, "products": products}

    data = base_data
    merged: dict[str, list[dict]] = {}
    for rule_id, rule, kind in registered:
        if kind.phase is kinds.CompilationPhase.DATA_CHANGE:
            result = run(rule_id, rule, kind, data)
            compiled[rule_id] = result
            for key, changes in result.data_changes.items():
                merged.setdefault(key, []).extend(changes)
            data = dataset.apply_changes(base_data, merged)

    for rule_id, rule, kind in registered:
        if kind.phase is kinds.CompilationPhase.CONSTRAINT:
            compiled[rule_id] = run(rule_id, rule, kind, data)

    return Program(base_data, data, merged, supplier_countries, compiled, [rule_id for rule_id, _ in rules])


@dataclasses.dataclass
class PlanOutcome:
    """A solved plan and the checker's verdict on it."""

    result: plan_model.SolveResult
    check: dict | None

    @property
    def ok(self) -> bool:
        return (
            self.result.has_plan
            and self.check is not None
            and self.check["valid"]
            and self.check["all_rules_obeyed"]
        )


def solve(
    program: Program,
    settings: plan_model.SolverSettings,
    hint: list[dict] | None = None,
    refine_gap: float | None = None,
    refine_budget: float = 0.0,
    approved: list[dict] | None = None,
    refine_deadline: float | None = None,
) -> PlanOutcome:
    """Solve the program and check the plan with the final test's checker.

    The first solve is hinted with ``hint`` (the agent passes the basic plan). With refine_gap set,
    a plan whose objective is more than refine_gap (relative) above the solver's bound gets a second,
    longer solve (REFINE_FACTOR times the deterministic time, capped at refine_budget wall-clock
    seconds and, with ``refine_deadline`` (a ``time.perf_counter()`` value), at the time left when the
    first solve ends). The second solve is hinted with ``approved`` (the plan that is live now) when given,
    else with ``hint``: on the late turns of a long case the live plan is closer to the optimum.

    ``hint`` and ``approved`` are also candidates on their own: a plan that already obeys every rule
    (and no rule adds a cost the checker does not see) is kept when it is not costlier. A rule that
    does not bind then leaves the plan unchanged, and removing a rule can keep the live plan.
    The cheapest checked plan wins; ties go to the basic-plan hint, then the solved plan.
    All inputs depend only on the data and the approved rules, so the result stays reproducible.
    """
    candidates = [_hint_outcome(program, hint)]
    if approved is not None and approved != hint:
        candidates.append(_hint_outcome(program, approved))
    result = plan_model.PlanModel(program.data, program.parts()).solve(settings, hint)
    if result.has_plan and refine_gap is not None and _relative_gap(result) > refine_gap:
        budget = min(settings.max_seconds, refine_budget)
        if refine_deadline is not None:
            budget = min(budget, refine_deadline - time.perf_counter())
        if budget >= MIN_REFINE_SECONDS:
            second_settings = dataclasses.replace(
                settings, deterministic_time=settings.deterministic_time * REFINE_FACTOR, max_seconds=budget
            )
            refine_hint = approved if approved is not None else hint
            second = plan_model.PlanModel(program.data, program.parts()).solve(second_settings, refine_hint)
            if second.has_plan and second.objective < result.objective:
                second.seconds = round(result.seconds + second.seconds, 1)
                result = second
    solved = None
    if result.has_plan:
        check = program.check_plan(result.orders)
        solved = PlanOutcome(result, check)
    ordered = [candidates[0], solved, *candidates[1:]]
    available = [outcome for outcome in ordered if outcome is not None and outcome.check is not None]
    if not available:
        return PlanOutcome(result, None)
    valid = [outcome for outcome in available if outcome.ok] or available
    best = valid[0]
    for outcome in valid[1:]:
        if outcome.check["cost"] < best.check["cost"] - 1e-6:
            best = outcome
    if best is not solved:
        best.result.seconds = result.seconds
    return best


def _hint_outcome(program: Program, hint: list[dict] | None) -> PlanOutcome | None:
    """Return the hint as a plan when it obeys all rules and no rule adds a cost the checker does not see."""
    if not hint or any(compiled.extra_costs for compiled in program.compiled.values()):
        return None
    check = program.check_plan(hint)
    if not (check["valid"] and check["all_rules_obeyed"]):
        return None
    return PlanOutcome(plan_model.SolveResult("FEASIBLE", list(hint), check["cost"], None, 0.0), check)


def _relative_gap(result: plan_model.SolveResult) -> float:
    if not result.objective or result.bound is None:
        return 0.0
    return (result.objective - result.bound) / abs(result.objective)

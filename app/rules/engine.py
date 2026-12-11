"""Compile a list of rules into one planning problem and solve it.

Order of compilation (fixed, so results are reproducible):
1. data facts (e.g. a corrected supplier country), which change how names resolve,
2. data changes, each against the data with the earlier changes applied,
3. constraint kinds, against the final data.
"""

import dataclasses

from app import dataset
from app.planning import model as plan_model
from app.rules import kinds, resolve, schema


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
        return [
            {"rule": rule_id, "description": "", "checks": self.compiled[rule_id].checks}
            for rule_id in (rule_ids or self.order)
            if self.compiled[rule_id].checks
        ]

    def issues(self, rule_id: str) -> list[resolve.Issue]:
        return self.compiled[rule_id].issues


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

    def run(rule_id: str, rule: schema.Rule, data: dict) -> kinds.Compiled:
        resolver = resolve.Resolver(data, supplier_countries, audit_findings)
        try:
            return kinds.get(rule.kind).compile(rule, resolver)
        except (kinds.RuleValueError, resolve.ResolveError, ValueError) as error:
            raise CompileError(rule_id, error) from error

    for rule_id, rule in rules:
        if rule.kind == "data_fact":
            compiled[rule_id] = run(rule_id, rule, base_data)
            supplier_countries.update(compiled[rule_id].supplier_countries)

    data = base_data
    merged: dict[str, list[dict]] = {}
    for rule_id, rule in rules:
        if rule.kind != "data_fact" and kinds.get(rule.kind).changes_data:
            result = run(rule_id, rule, data)
            compiled[rule_id] = result
            for key, changes in result.data_changes.items():
                merged.setdefault(key, []).extend(changes)
            data = dataset.apply_changes(base_data, merged)

    for rule_id, rule in rules:
        if not kinds.get(rule.kind).changes_data:
            compiled[rule_id] = run(rule_id, rule, data)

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
    program: Program, settings: plan_model.SolverSettings, hint: list[dict] | None = None
) -> PlanOutcome:
    """Solve the program and check the plan with the final test's checker."""
    built = plan_model.PlanModel(program.data, program.parts())
    result = built.solve(settings, hint)
    if not result.has_plan:
        return PlanOutcome(result, None)
    check = dataset.checker.check_plan(
        program.base_data, result.orders, program.checker_rules(), program.data_changes or None
    )
    return PlanOutcome(result, check)

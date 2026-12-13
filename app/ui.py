"""The planner UI's view of a session (app/web), on top of the production Agnes in app/agent.py.

Nothing here decides anything. The six calls of the final test work the same with or without it:
the session only records what each call did (its steps, its reply, the files sent) and turns the
agent's state into one read-only snapshot, GET /ui/state. Every view is built from facts the agent
and the final test's checker already computed.
"""

import base64
import binascii
import json
import logging
import threading
import time

from app import agent as agent_module, dataset, explain

LOGGER = logging.getLogger(__name__)
KEEP_LOG = 60


def _jsonable(value):
    """Plain JSON values: tuples become lists, sets sorted lists, everything else its text."""
    return json.loads(json.dumps(value, default=lambda v: sorted(v) if isinstance(v, (set, frozenset)) else str(v)))


class Session:
    """The conversation as the planner UI shows it. Implements the agent's trace (step, note)."""

    def __init__(self, agent: agent_module.Agent):
        self.agent = agent
        self.lock = threading.Lock()
        self.clear()

    def clear(self) -> None:
        with self.lock:
            self.log: list[dict] = []
            self.runs: dict[int, dict] = {}
            self.files: dict[str, bytes] = {}
            self.proposals: dict[int, dict] = {}     # run id -> the view of the proposal it made, computed once
            self.rule_views: dict[str, dict] = {}    # rule id -> its view, kept once approved
            self.approved_runs: list[int] = []
            self.pending_run: int | None = None
            self.pending_made = None  # the agent's pending proposal that run pending_run made
            self.last: dict | None = None
            self.approved: dict | None = None
            self.run: dict | None = None
            self.count = 0

    # The agent's trace ---------------------------------------------------------------------

    def step(self, key: str, label: str, detail: str = "") -> None:
        with self.lock:
            run = self.run
            if run is None or run.get("ended") is not None:
                return
            now = time.time()
            if run["steps"] and run["steps"][-1].get("ended") is None:
                run["steps"][-1]["ended"] = now
            run["steps"].append({"key": key, "label": label, "detail": detail, "started": now, "ended": None})

    def note(self, **result) -> None:
        with self.lock:
            run = self.run
            if run is not None and run["steps"]:
                run["steps"][-1].setdefault("result", {}).update(_jsonable(result))

    # Calls ---------------------------------------------------------------------------------

    def begin(self, text: str, files: list[dict], kind: str = "message", finding: str | None = None) -> None:
        """A call that ends in a reply starts: a message, or a finding proposed from the planner log."""
        names = []
        with self.lock:
            self.count += 1
            number = self.count
            for index, file in enumerate(files or [], 1):
                name = str(file.get("name") or f"attachment-{index}")
                try:
                    self.files[f"{number}/{name}"] = base64.b64decode(file.get("content_base64") or "", validate=False)
                except (binascii.Error, ValueError):
                    self.files[f"{number}/{name}"] = b""
                names.append(name)
            now = time.time()
            self.run = self.runs[number] = {"id": number, "text": text, "files": names, "kind": kind,
                                            "finding": finding, "started": now, "steps": [], "ended": None}
            self.log.append({"role": "planner", "text": text, "files": names, "run": number, "at": now,
                             "kind": kind, "finding": finding})
            self.pending_run = None  # a new call replaces an open proposal
            self.pending_made = None
        self.agent.trace = self

    def finish(self, reply: dict) -> None:
        self.agent.trace = None
        view = None
        if reply.get("type") == "proposal" and self.agent.pending is not None:
            try:
                view = proposal_view(self, self.agent, self.agent.pending)
            except Exception:  # noqa: BLE001 - the view must never break a call.
                LOGGER.exception("The proposal view failed")
        with self.lock:
            run, now = self.run, time.time()
            if run is None:
                return
            if run["steps"] and run["steps"][-1].get("ended") is None:
                run["steps"][-1]["ended"] = now
            run["ended"] = now
            if view is not None:
                view["run_id"] = run["id"]
                self.proposals[run["id"]] = view
                self.pending_run = run["id"]
                self.pending_made = self.agent.pending
            self.last = {"type": reply.get("type"), "text": reply.get("text", ""), "at": now, "run": run["id"]}
            self.log.append({"role": "agnes", "type": reply.get("type"), "text": reply.get("text", ""), "at": now,
                             "run": run["id"], "seconds": round(now - run["started"], 1)})

    def approved_change(self, had_pending: bool) -> None:
        """After POST /approve: which run's proposal went live."""
        if not had_pending:
            return
        with self.lock:
            run_id = self.pending_run
            view = self.proposals.get(run_id) if run_id is not None else None
            if view is not None:
                for rule in view["new"]:
                    self.rule_views[rule["id"]] = rule
                self.approved = view
                self.approved_runs.append(run_id)
            self.pending_run = None
            self.pending_made = None
            added = [r["id"] for r in (view or {}).get("new", [])]
            removed = [r["id"] for r in (view or {}).get("removed", [])]
            parts = (["Approved " + ", ".join(added)] if added else []) + (["removed " + ", ".join(removed)] if removed else [])
            text = " · ".join(parts) if parts else "Approved the proposal"
            self.last = {"type": "approved", "text": "", "at": time.time(), "run": run_id}
            self.log.append({"role": "planner", "type": "approved", "at": time.time(), "text": text[0].upper() + text[1:]})

    def pending_run_of(self, pending) -> int | None:
        """The id of the run that made ``pending`` (the agent's open proposal), or None if no run shown made it."""
        with self.lock:
            if pending is None or pending is not self.pending_made:
                return None
            return self.pending_run

    def discarded(self) -> None:
        with self.lock:
            self.pending_run = None
            self.pending_made = None
            self.last = {"type": "discarded", "text": "Proposal discarded. The live plan did not change.",
                         "at": time.time(), "run": None}
            self.log.append({"role": "planner", "type": "discarded", "text": "Discarded the proposal", "at": time.time()})

    def rejected(self, reply: dict, title: str) -> None:
        with self.lock:
            if self.agent.pending is None:
                self.pending_run = None
                self.pending_made = None
            self.log.append({"role": "planner", "type": "rejected", "at": time.time(),
                             "text": f"Rejected the habit “{title}”" if reply.get("type") == "rejected" else reply.get("text", "")})

    # The snapshot --------------------------------------------------------------------------

    def state(self) -> dict:
        agent = self.agent
        data = agent.data
        with self.lock:
            snapshot = _jsonable({
                "log": self.log[-KEEP_LOG:],
                "runs": self.runs,
                "proposals": self.proposals,
                "approved_runs": self.approved_runs,
                "last": self.last,
                "run": self.run,
                "busy": self.run is not None and self.run.get("ended") is None,
                "pending": self.proposals.get(self.pending_run) if self.pending_run is not None else None,
                "approved": self.approved,
            })
            views = dict(self.rule_views)
        if agent.pending is None:
            snapshot["pending"] = None
        active = list(agent.active)
        try:
            discoveries = agent.discoveries()
        except Exception:  # noqa: BLE001 - the view must never break the service.
            LOGGER.exception("The findings view failed")
            discoveries = {"available": False, "discoveries": [], "one_offs": []}
        return {
            **snapshot,
            "ready": agent.ready.is_set(),
            "model": agent.settings.model,
            "workspace": workspace(data),
            "basic_cost": agent.basic_check["cost"] if agent.basic_check else None,
            "live": {
                "summary": plan_summary(agent.orders, agent.check),
                "rules": [_jsonable(views.get(stored.id) or rule_view(data, stored, None)) for stored in active],
            },
            "issues": [issue_view(finding) for finding in agent.findings],
            "rule_count": len(active),
            "discoveries": _jsonable(discoveries),
            "now": time.time(),
        }


# Views ---------------------------------------------------------------------------------------

COST_PARTS = ("purchase", "order", "storage", "shortage", "remaining_stock_value", "penalties")


def plan_summary(orders: list[dict], check: dict | None) -> dict:
    check = check or {}
    return {
        "cost": check.get("cost"),
        "order_lines": len(orders),
        "suppliers_used": len({line["SupplierId"] for line in orders}),
        "lost_units": check.get("lost_sales_units"),
        "parts": {name: round(check.get("cost_parts", {}).get(name, 0.0), 2) for name in COST_PARTS},
    }


def issue_view(finding) -> dict:
    value = "" if finding.value in (None, "") else f" ({finding.value!r})"
    text = f"{finding.entity} {finding.name}: {finding.field}{value} {finding.problem}"
    if finding.hint:
        text += f"; {finding.hint}"
    return {"entity": finding.entity, "field": finding.field, "text": text}


def workspace(data: dict) -> dict:
    return {
        "products": len(data["products"]),
        "suppliers": len(data["suppliers"]),
        "warehouses": [w["name"] for w in data["warehouses"].values()],
        "weeks": len(data["weeks"]),
        "planning_start": data["planning_start"].isoformat(),
        "categories": sorted({p["category"] for p in data["products"].values()}),
        "names": {
            "products": {i: p["name"] for i, p in data["products"].items()},
            "suppliers": {i: s["name"] for i, s in data["suppliers"].items()},
            "warehouses": {i: w["name"] for i, w in data["warehouses"].items()},
        },
    }


def _names(ids, table: dict) -> list[str] | None:
    return None if ids is None else [table[i]["name"] for i in ids if i in table]


def scope_view(data: dict, scope: dict) -> dict:
    """The ids a compiled rule covers, as names. None means: not limited."""
    lanes = scope.get("lanes")
    products = scope.get("products")
    suppliers = scope.get("suppliers")
    if lanes is not None:
        products = products if products is not None else sorted({p for _, p in lanes})
        suppliers = suppliers if suppliers is not None else sorted({s for s, _ in lanes})
    return {
        "products": _names(products, data["products"]),
        "suppliers": _names(suppliers, data["suppliers"]),
        "warehouses": _names(scope.get("warehouses"), data["warehouses"]),
        "weeks": list(scope["weeks"]) if scope.get("weeks") is not None else None,
        "all_products": len(data["products"]),
    }


def rule_view(data: dict, stored, program) -> dict:
    """A rule as the UI shows it: the stored entry plus what it covers in the data."""
    rule = stored.rule
    compiled = program.compiled.get(stored.id) if program is not None else None
    try:
        text = explain.rule_text(stored.id, rule, rule.description)
    except Exception:  # noqa: BLE001 - a description must never break the view.
        text = rule.description
    return {
        "id": stored.id,
        "type": rule.kind,
        "description": rule.description,
        "text": text,
        "source": stored.source or "message",
        "source_text": stored.source_quote,
        "scope": scope_view(program.data if program else data, compiled.scope) if compiled else None,
        "checks": len(compiled.checks) if compiled else None,
        "params": rule.params.model_dump(mode="json", exclude_none=True, exclude_defaults=True),
        # What GET /rules returns for it once it is live.
        "data": {"id": stored.id, "description": rule.description, "source_quote": stored.source_quote,
                 "approved_turn": stored.approved_turn, "rule": rule.model_dump(mode="json", exclude_defaults=True)},
    }


def unchanged_orders_reason(comparison: dict, added: list) -> str | None:
    """Describe no order changes using the checked comparison, without inferring from cost."""
    lines = comparison["lines"]
    if any(lines[key] for key in ("added", "removed", "changed")):
        return None
    if len(added) == 1 and added[0].rule.kind == "lost_sales_max":
        params = added[0].rule.params
        limit = params.value if params.value is not None else params.units
        scoped = [product for product in comparison["products"] if product["in_scope"]]
        if (limit == 0 and not comparison["all_products"] and scoped
                and len(scoped) == comparison["focus_products"]
                and all(product["lost_before"] == 0 for product in scoped)):
            return (
                "The current plan already has zero lost sales for the products covered by this rule. "
                "No orders need to change."
            )
    return "The current orders already satisfy these rules, so no orders need to change."


def proposal_view(session: Session, agent: agent_module.Agent, pending) -> dict:
    data = pending.program.data
    scope = agent._scope_products(pending)  # noqa: SLF001 - the same scope the explanation uses
    with session.lock:
        views = dict(session.rule_views)
    removed = [views.get(stored.id) or rule_view(agent.data, stored, None) for stored in pending.removed]
    comparison = compare(data, agent.orders, pending.orders, agent.check, pending.check, scope)
    return _jsonable({
        "new": [rule_view(agent.data, stored, pending.program) for stored in pending.added],
        "removed": removed,
        "other_rules": [stored.id for stored in pending.rules if stored not in pending.added],
        "notes": pending.notes,
        "solve": {"cost": pending.check["cost"]},
        "explanation": "\n".join(explain.cost_change(agent.check, pending.check)),
        "compare": comparison,
        "unchanged_orders_reason": unchanged_orders_reason(comparison, pending.added),
    })


def compare(data: dict, old_orders: list[dict], new_orders: list[dict], old_check: dict | None, new_check: dict,
            products_in_scope: set[int] | None) -> dict:
    """The difference between the live plan and a proposal: lines, units per product, stock by week, cost by part.

    Both plans are simulated on the proposal's data (with the data changes of its rules), like the checker does.
    """
    checker = dataset.checker
    old_lines, _ = checker.read_orders(data, old_orders)
    new_lines, _ = checker.read_orders(data, new_orders)
    old_sim, new_sim = checker.simulate(data, old_lines), checker.simulate(data, new_lines)
    old_units: dict[int, int] = {}
    new_units: dict[int, int] = {}
    for lines, units in ((old_lines, old_units), (new_lines, new_units)):
        for (_, product_id, _, _), quantity in lines.items():
            units[product_id] = units.get(product_id, 0) + quantity
    scope = products_in_scope or set()
    lost_old: dict[int, int] = {}
    lost_new: dict[int, int] = {}
    for sim, lost in ((old_sim, lost_old), (new_sim, lost_new)):
        for (product_id, _, _), units in sim["lost_sales"].items():
            lost[product_id] = lost.get(product_id, 0) + units

    products = []
    for product_id in sorted(set(old_units) | set(new_units) | scope):
        before, after = old_units.get(product_id, 0), new_units.get(product_id, 0)
        lost_before, lost_after = lost_old.get(product_id, 0), lost_new.get(product_id, 0)
        if before == after and lost_before == lost_after and product_id not in scope:
            continue
        product = data["products"][product_id]
        products.append({"id": product_id, "name": product["name"], "category": product["category"],
                         "before": before, "after": after, "in_scope": product_id in scope,
                         "lost_before": lost_before, "lost_after": lost_after})
    products.sort(key=lambda p: (-abs(p["after"] - p["before"]), not p["in_scope"], p["name"]))

    if products_in_scope:
        focus = products_in_scope
    else:
        focus = {p["id"] for p in products if p["before"] != p["after"]} or set(data["products"])
    stock_by_week = [
        {"week": week,
         "before": sum(v for (p, _, w), v in old_sim["end_stock"].items() if w == week and p in focus),
         "after": sum(v for (p, _, w), v in new_sim["end_stock"].items() if w == week and p in focus)}
        for week in data["weeks"]
    ]
    old_parts = (old_check or {}).get("cost_parts", {})
    new_parts = new_check.get("cost_parts", {})
    old_cost = (old_check or {}).get("cost", 0.0)
    keys = set(old_lines) | set(new_lines)
    return {
        "cost_before": old_cost, "cost_after": new_check["cost"], "cost_delta": new_check["cost"] - old_cost,
        "lines": {"added": sum(1 for k in keys if k not in old_lines),
                  "removed": sum(1 for k in keys if k not in new_lines),
                  "changed": sum(1 for k in keys if k in old_lines and k in new_lines and old_lines[k] != new_lines[k]),
                  "before": len(old_lines), "after": len(new_lines)},
        "lost_before": (old_check or {}).get("lost_sales_units", 0), "lost_after": new_check.get("lost_sales_units", 0),
        "parts": [{"name": name, "before": round(old_parts.get(name, 0.0), 2), "after": round(new_parts.get(name, 0.0), 2)}
                  for name in COST_PARTS],
        "products": products[:12],
        "products_total": len(products),
        "focus_products": len(focus),
        "all_products": products_in_scope is None,
        "stock_by_week": stock_by_week,
    }

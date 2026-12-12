"""The service of the final test: six JSON calls on port 8000.

    POST /message  -> LangGraph agent -> rule changes -> conflict checks and a solve -> proposal (kept pending)
                      | question | data_gap | decline
    POST /approve  -> make the checked proposal live: its rules and the plan solved for it
    GET  /plan, GET /rules, POST /reset, GET /health, and GET / for the planner chat (app/chat.html)
"""

import base64
import binascii
import json
import os
import shutil
import sys
import threading
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "planner")]
import planner  # noqa: E402
from agent import graph, tracing  # noqa: E402
from rules import compile as compile_rules, data_quality, engine, feasibility, registry  # noqa: E402

DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "data" / "db.sqlite"))
ORIGINAL_DB_PATH = DB_PATH.with_suffix(".original.sqlite")
PORT = int(os.environ.get("PORT", "8000"))
# Solver budget in deterministic time: same rules + same data -> same plan.
SOLVE_TIME = float(os.environ.get("SOLVE_TIME", "60"))
# Budget of a solve with rules that starts from the basic plan and repairs it (see engine.solve).
RULE_SOLVE_TIME = float(os.environ.get("RULE_SOLVE_TIME", "30"))


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.rules: list[dict] = []
        self.pending: dict | None = None   # a checked proposal: rules, plan and explanation, not live yet
        self.history: list[dict] = []      # the conversation since the last reset
        self.next_rule_number = 1
        self.plan: dict | None = None
        self.cost: float | None = None
        self.basic: tuple[dict, float] | None = None
        self.data = None
        self.issues = []
        # One Langfuse session per conversation: a new id at each reset.
        self.session_id = str(uuid.uuid4())

    def reset(self) -> None:
        shutil.copyfile(ORIGINAL_DB_PATH, DB_PATH)
        self.data = planner.load_data(str(DB_PATH))
        self.issues = data_quality.scan(self.data)
        self.rules, self.pending, self.history, self.next_rule_number = [], None, [], 1
        self.session_id = str(uuid.uuid4())
        # The plan without rules never changes, so calculate it only once.
        if self.basic is None:
            with tracing.observe("agnes-basic-plan", as_type="chain", trace_name="agnes-basic-plan"):
                result = solve(self.data, [])
            tracing.flush()
            self.basic = ({"orders": result["orders"], "explanation": "Basic plan: no rules are active.",
                           "cost": result["cost"]}, result["cost"])
        self.plan, self.cost = self.basic


def solve(data, rules: list[dict], budget: float | None = None, hint: list[dict] | None = None) -> dict:
    # More rules make the search harder; the budget is still deterministic, so plans stay reproducible.
    # A hinted solve repairs the hint, which needs a much smaller budget than a search from scratch.
    base = RULE_SOLVE_TIME if hint is not None else SOLVE_TIME
    budget = budget or (1.5 * base if len(rules) >= 5 else base)
    with tracing.observe("cp-sat-solve", input={"rule_ids": [r["id"] for r in rules], "deterministic_time": budget,
                                                "hint": hint is not None}) as span:
        result = engine.solve(data, rules, budget, hint, repair_hint=hint is not None)
        span.update(output={k: v for k, v in result.items() if k != "orders"} | {"order_lines": len(result.get("orders", []))},
                    level="DEFAULT" if result["status"] == "feasible" else "WARNING")
    return result


def units_by_product(orders: list) -> dict[int, int]:
    totals = {}
    for line in orders:
        totals[line["ProductId"]] = totals.get(line["ProductId"], 0) + line["Quantity"]
    return totals


def explain(data, new_rules: list[dict], removed: list[dict], old_orders: list, new_orders: list,
            old_cost: float, new_cost: float) -> str:
    old_units, new_units = units_by_product(old_orders), units_by_product(new_orders)
    products = sorted({p for rule in new_rules + removed for p in registry.affected_products(rule, data)})
    changes = [
        f"- {data.products[p]['name']}: {old_units.get(p, 0):,} → {new_units.get(p, 0):,} units ordered"
        for p in products if old_units.get(p, 0) != new_units.get(p, 0)
    ]
    lines = []
    if new_rules:
        lines.append("New: " + "; ".join(f"{r['id']} {r['description']}" for r in new_rules) + ".")
    if removed:
        lines.append("Removed: " + "; ".join(f"{r['id']} {r['description']}" for r in removed) + ".")
    lines += [
        f"The plan has {len(new_orders)} order lines (before: {len(old_orders)}). "
        f"Its cost changes by {new_cost - old_cost:+,.0f} euros to {new_cost:,.0f} euros.",
        *(["Ordered units of the products these rules cover:", *changes[:25]] if changes else
          ["The orders of the products these rules cover did not change."]),
    ]
    for rule in new_rules:
        lines += ["", f"{rule['id']} (source: {rule.get('source', 'message')}):", registry.describe(rule, data)]
    return "\n".join(lines)


def decode_files(files: list) -> dict[str, bytes]:
    """The attachments of a message as file name -> bytes. A file that cannot be decoded is reported by name."""
    attachments = {}
    for number, file in enumerate(files or [], 1):
        name = str(file.get("name") or f"attachment-{number}")
        try:
            attachments[name] = base64.b64decode(file.get("content_base64") or "", validate=False)
        except (binascii.Error, ValueError):
            attachments[name] = b""
    return attachments


def check_proposal(state: State, text: str, changes: dict) -> dict:
    """Solve the proposal before answering: only a rule set with a plan becomes a proposal.

    Returns the reply. For a proposal, state.pending holds the checked rules and plan until /approve.
    """
    removed = [r for r in state.rules if r["id"] in changes["remove"]]
    new_rules = [{"id": f"R{state.next_rule_number + n}", **rule} for n, rule in enumerate(changes["add"])]
    new_ids = {r["id"] for r in new_rules}
    candidate = [r for r in state.rules if r["id"] not in changes["remove"]] + new_rules
    planning_data = registry.apply_data_changes(state.data, candidate)

    # 1. Fast checks with numbers: contradicting bounds, minimums above the warehouse capacity.
    findings = [f for f in feasibility.check(candidate, planning_data) if new_ids & set(f.rule_ids)]
    if findings:
        return _conflict_reply(state, findings[0].rule_ids, new_ids, findings[0].text)

    # 2. Solve the whole candidate rule set.
    # Start from the basic plan and repair it. Not from the current plan: then the plan would depend on the
    # order in which the rules arrived, and the same rules must always give the same plan.
    result = solve(state.data, candidate, hint=state.basic[0]["orders"])
    if result["status"] != "feasible":
        alone = solve(state.data, new_rules, SOLVE_TIME / 2) if new_rules else {"status": "feasible"}
        reason = "the solver proved that no plan exists" if result["status"] == "infeasible" else \
            f"the solver found no plan within its time budget"
        if alone["status"] == "feasible" and len(candidate) > len(new_rules):
            others = [r["id"] for r in candidate if r["id"] not in new_ids]
            return _conflict_reply(state, others, new_ids, f"With all active rules together, {reason}.")
        return {"type": "decline", "text": f"I cannot apply this: {reason} for "
                + "; ".join(r["description"] for r in new_rules) + ". Please change the values or the scope."}

    explanation = explain(planning_data, new_rules, removed, state.plan["orders"], result["orders"], state.cost, result["cost"])
    state.pending = {"rules": candidate, "new": new_rules, "removed": removed,
                     "plan": {"orders": result["orders"], "explanation": explanation, "cost": result["cost"]},
                     "cost": result["cost"]}
    notes = [note for rule in new_rules for note in compile_rules.data_notes(rule, state.data, state.issues)]
    parts = [f"I understood: {text}"]
    parts += [f"{r['id']} (source: {r['source']}):\n{registry.describe(r, planning_data)}" for r in new_rules]
    parts += [f"Remove {r['id']}: {r['description']}" for r in removed]
    parts += notes
    parts.append(f"With this change the plan costs {result['cost']:,.0f} euros ({result['cost'] - state.cost:+,.0f}). "
                 "Approve to activate.")
    return {"type": "proposal", "text": "\n\n".join(parts)}


def _conflict_reply(state: State, rule_ids: list[str], new_ids: set[str], detail: str) -> dict:
    active = [r for r in state.rules if r["id"] in rule_ids and r["id"] not in new_ids]
    for new_id in sorted(new_ids, reverse=True):  # a proposal that is never activated has no id for the planner
        detail = detail.replace(f"{new_id} (", "the new rule (").replace(f"of {new_id} ", "of the new rule ")
    if not active:
        return {"type": "decline", "text": f"This rule is impossible: {detail} Please choose other values."}
    names = "; ".join(f"{r['id']}: {r['description']}" for r in active)
    return {"type": "question", "text": f"This rule conflicts with the active rule {names}. {detail} "
                                        f"Should I replace or limit {', '.join(r['id'] for r in active)}, "
                                        "or apply the new rule only where it does not conflict?"}


def handle_message(state: State, text: str, files: list) -> dict:
    state.pending = None  # a new message replaces an unapproved proposal
    attachments = decode_files(files)
    trace_input = {"text": text, "files": [{"name": name, "bytes": len(content)} for name, content in attachments.items()]}
    with tracing.observe("agnes-message", as_type="agent", input=trace_input, session_id=state.session_id,
                         trace_name="agnes-message", metadata={"active_rule_ids": [r["id"] for r in state.rules]}) as obs:
        try:
            reply, changes = graph.run(text, state.rules, str(DB_PATH), state.data, attachments, state.history)
            if reply["type"] == "proposal":
                reply = check_proposal(state, reply["text"], changes)
        except Exception as error:  # an error must not break the interface
            traceback.print_exc()
            state.pending = None
            reply = {"type": "decline", "text": f"I could not process this message: {error}"}
            obs.update(level="ERROR", status_message=str(error))
        obs.update(output={"reply": reply, "pending_rule_ids": [r["id"] for r in (state.pending or {}).get("new", [])]})
    tracing.flush()
    state.history.append({"planner": text, "files": list(attachments), "type": reply["type"], "reply": reply["text"]})
    return reply


def handle_approve(state: State) -> dict:
    pending = state.pending
    if pending is None:
        return state.plan
    with tracing.observe("agnes-approve", as_type="chain", input={"new": [r["id"] for r in pending["new"]],
                         "removed": [r["id"] for r in pending["removed"]]}, session_id=state.session_id,
                         trace_name="agnes-approve") as obs:
        state.rules, state.plan, state.cost = pending["rules"], pending["plan"], pending["cost"]
        state.next_rule_number += len(pending["new"])
        state.pending = None
        obs.update(output={"order_lines": len(state.plan["orders"]), "cost": state.cost,
                           "explanation": state.plan["explanation"]})
    tracing.flush()
    state.history.append({"planner": "(approved)", "type": "approval", "reply": state.plan["explanation"][:300]})
    return state.plan


STATE = State()


class Handler(BaseHTTPRequestHandler):
    def reply(self, body: dict, status: int = 200) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        if self.path == "/":  # the planner chat (app/chat.html); the final test uses only the JSON calls
            payload = (ROOT / "app" / "chat.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        elif self.path == "/health":
            self.reply({"status": "ok"})
        elif self.path == "/plan":
            self.reply(STATE.plan)
        elif self.path == "/rules":
            self.reply({"rules": STATE.rules})
        else:
            self.reply({"error": "unknown path"}, 404)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        with STATE.lock:
            if self.path == "/reset":
                STATE.reset()
                self.reply({"status": "ok"})
            elif self.path == "/message":
                self.reply(handle_message(STATE, body.get("text", ""), body.get("files") or []))
            elif self.path == "/approve":
                self.reply(handle_approve(STATE))
            else:
                self.reply({"error": "unknown path"}, 404)

    def log_message(self, format: str, *arguments) -> None:
        print(f"{self.command} {self.path}", flush=True)


def main() -> None:
    if not ORIGINAL_DB_PATH.exists():
        shutil.copyfile(DB_PATH, ORIGINAL_DB_PATH)
    print(f"Model {graph.MODEL}. Calculating the basic plan ...", flush=True)
    STATE.reset()
    print(f"Ready on port {PORT}.", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()

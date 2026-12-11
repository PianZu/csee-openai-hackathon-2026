"""The service of the final test: six JSON calls on port 8000.

    POST /message  -> LangGraph agent -> proposal (kept pending) | question | data_gap | decline
    POST /approve  -> activate the pending rule, solve, return the plan with an explanation
    GET  /plan, GET /rules, POST /reset, GET /health
"""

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
from rules import registry  # noqa: E402

DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "data" / "db.sqlite"))
ORIGINAL_DB_PATH = DB_PATH.with_suffix(".original.sqlite")
PORT = int(os.environ.get("PORT", "8000"))
# Solver budget in deterministic time: same rules + same data -> same plan.
SOLVE_TIME = float(os.environ.get("SOLVE_TIME", "60"))


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.rules: list[dict] = []
        self.pending_rule: dict | None = None
        self.plan: dict | None = None
        self.cost: float | None = None
        self.basic: tuple[dict, float] | None = None
        self.data = None
        # One Langfuse session per conversation: a new id at each reset.
        self.session_id = str(uuid.uuid4())

    def reset(self) -> None:
        shutil.copyfile(ORIGINAL_DB_PATH, DB_PATH)
        self.data = planner.load_data(str(DB_PATH))
        self.rules, self.pending_rule = [], None
        self.session_id = str(uuid.uuid4())
        # The plan without rules never changes, so calculate it only once.
        if self.basic is None:
            with tracing.observe("agnes-basic-plan", as_type="chain", trace_name="agnes-basic-plan"):
                orders, cost = solve(self.data, [])
            tracing.flush()
            self.basic = ({"orders": orders, "explanation": "Basic plan: no rules are active."}, cost)
        self.plan, self.cost = self.basic


def solve(data, rules: list[dict]) -> tuple[list[dict], float]:
    with tracing.observe("cp-sat-solve", input={"rules": rules, "deterministic_time": SOLVE_TIME}) as span:
        model = planner.build_model(data)
        registry.apply_all(model, data, rules)
        result = planner.solve(model, SOLVE_TIME)
        if result is None:
            span.update(level="ERROR", status_message="no feasible plan")
            raise RuntimeError("the solver found no plan that obeys all active rules")
        span.update(output={key: result[key] for key in ("status", "cost", "lower_bound", "seconds")}
                    | {"order_lines": len(result["orders"])})
    return result["orders"], result["cost"]


def explain(data, rule: dict, old_orders: list, new_orders: list, old_cost: float, new_cost: float) -> str:
    def units_by_product(orders):
        totals = {}
        for line in orders:
            totals[line["ProductId"]] = totals.get(line["ProductId"], 0) + line["Quantity"]
        return totals

    old_units, new_units = units_by_product(old_orders), units_by_product(new_orders)
    changes = [
        f"- {data.products[p]['name']}: {old_units.get(p, 0):,} → {new_units.get(p, 0):,} units ordered"
        for p in rule["product_ids"] if old_units.get(p, 0) != new_units.get(p, 0)
    ]
    delta = new_cost - old_cost
    return "\n".join([
        f"Rule {rule['id']} is active: \"{rule['source_text']}\"",
        f"The plan now has {len(new_orders)} order lines (before: {len(old_orders)}). "
        f"Its cost changes by {delta:+,.0f} euros to {new_cost:,.0f} euros.",
        *(["Changes for the products of the rule:", *changes] if changes else
          ["The products of the rule needed no extra orders."]),
        "",
        registry.describe(rule, data),
    ])


def handle_message(state: State, text: str, files: list) -> dict:
    state.pending_rule = None  # a new message replaces an unapproved proposal
    trace_input = {"text": text, "files": [f.get("name") for f in files]}
    with tracing.observe("agnes-message", as_type="agent", input=trace_input, session_id=state.session_id,
                         trace_name="agnes-message", metadata={"active_rule_ids": [r["id"] for r in state.rules]}) as obs:
        try:
            reply, rule = graph.run(text, state.rules, str(DB_PATH), state.data)
        except Exception as error:  # an error must not break the interface
            traceback.print_exc()
            reply, rule = {"type": "decline", "text": f"I could not process this message: {error}"}, None
            obs.update(level="ERROR", status_message=str(error))
        obs.update(output={"reply": reply, "rule": rule})
    tracing.flush()
    if reply["type"] == "proposal":
        state.pending_rule = rule
    return reply


def handle_approve(state: State) -> dict:
    rule = state.pending_rule
    if rule is None:
        return state.plan
    rule = {"id": f"R{len(state.rules) + 1}", **rule}
    candidate = state.rules + [rule]
    with tracing.observe("agnes-approve", as_type="chain", input={"rule": rule}, session_id=state.session_id,
                         trace_name="agnes-approve") as obs:
        orders, cost = solve(state.data, candidate)
        explanation = explain(state.data, rule, state.plan["orders"], orders, state.cost, cost)
        obs.update(output={"order_lines": len(orders), "cost": cost, "cost_before": state.cost,
                           "explanation": explanation})
    tracing.flush()
    state.plan = {"orders": orders, "explanation": explanation}
    state.rules, state.cost, state.pending_rule = candidate, cost, None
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
        if self.path == "/health":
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
                try:
                    self.reply(handle_approve(STATE))
                except Exception as error:
                    traceback.print_exc()
                    self.reply({**STATE.plan, "explanation": f"The rule was not activated: {error}"})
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

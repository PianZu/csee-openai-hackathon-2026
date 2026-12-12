"""Planning service with candidate solving and approval."""

import base64
import json
import os
import shutil
import sys
from uuid import uuid4
from threading import RLock
from time import monotonic
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(KIT / "legacy"), str(KIT)]  # legacy/: the old interpreter and tracing
from agent import tracing  # noqa: E402
from planner import planner  # noqa: E402
from interpreter import interpret_message  # noqa: E402
from interpreter.attachments import extract_attachment  # noqa: E402
from planner.rules import apply_rules, capacity_overrides  # noqa: E402

DB_PATH = Path(os.environ.get("DB_PATH", KIT / "data" / "db.sqlite"))
# The original data, so that a reset can restore it.
ORIGINAL_DB_PATH = DB_PATH.with_suffix(".original.sqlite")
PORT = int(os.environ.get("PORT", "8000"))
USE_PLAN_HINTS = os.getenv("PLAN_USE_PRIOR_HINT", "0") == "1"


class State:
    """All that the system remembers between calls."""

    def __init__(self):
        self.lock = RLock()
        self.interpreter = interpret_message
        self.session_id = str(uuid4())
        self.rules = []
        self.next_rule_id = 1
        self.corrections = []
        self.clarification = []
        self.pending_proposal = None
        self.plan = None
        self.basic_plan = None

    def reset(self):
        shutil.copyfile(ORIGINAL_DB_PATH, DB_PATH)
        self.session_id = str(uuid4())
        self.rules, self.pending_proposal = [], None
        self.next_rule_id = 1
        self.corrections, self.clarification = [], []
        # The plan without rules is always the same, so calculate it only one time.
        if self.basic_plan is None:
            with tracing.observe("agnes-basic-plan", as_type="chain", trace_name="agnes-basic-plan"):
                self.basic_plan = calculate_plan(self.rules)
            tracing.flush()
            if "orders" not in self.basic_plan:
                raise RuntimeError("Could not calculate the baseline plan")
        self.plan = self.basic_plan


def calculate_plan(
    rules: list, *, feasibility_only: bool = False, previous_orders: list[dict] | None = None,
) -> dict:
    mode = "feasibility" if feasibility_only else "optimization"
    with tracing.observe("cp-sat-solve", metadata={"mode": mode, "rule_count": len(rules)}) as obs:
        data = planner.load_data(str(DB_PATH))
        model = planner.build_model(data, capacity_overrides(rules))
        apply_rules(model, data, rules)
        if previous_orders is not None and not feasibility_only:
            planner.hint_from_orders(model, data, previous_orders)
        result = planner.solve(model, report_failure=True, wall_time=85, feasibility_only=feasibility_only)
        obs.update(output={key: result[key] for key in ("status", "cost", "lower_bound", "seconds") if key in result}
                   | {"order_lines": len(result.get("orders", []))})
        return result


def keep_cheaper_plan(candidate: dict, approved: dict, rules: list) -> tuple[dict, bool]:
    if candidate["status"] == "INFEASIBLE":
        return candidate, False
    data = planner.load_data(str(DB_PATH))
    model = planner.build_model(data, capacity_overrides(rules))
    apply_rules(model, data, rules)
    previous = planner.validate_existing_orders(model, data, approved["orders"])
    if previous is None or ("orders" in candidate and candidate["cost"] <= previous["cost"]):
        return candidate, False
    return {**candidate, **previous, "status": "FEASIBLE"}, True


def handle_message(state: State, text: str, files: list) -> dict:
    state.pending_proposal = None
    metrics = {"event": "planning_message", "interpretation_seconds": None, "solves": []}

    def respond(result: dict, reason: str) -> dict:
        print(json.dumps({**metrics, "outcome": result["type"], "reason": reason}), flush=True)
        return result

    def solve_candidate(rules: list, *, feasibility_only: bool = False) -> dict:
        started = monotonic()
        result = calculate_plan(
            rules, feasibility_only=feasibility_only,
            previous_orders=state.plan["orders"] if USE_PLAN_HINTS and not feasibility_only else None,
        )
        metrics["solves"].append({
            "mode": "feasibility" if feasibility_only else "optimization",
            "seconds": round(monotonic() - started, 3),
            "status": result["status"],
        })
        return result

    try:
        attachments = [
            extract_attachment(file["name"], base64.b64decode(file["content_base64"], validate=True))
            for file in files
        ]
    except (KeyError, ValueError) as exc:
        return respond({"type": "question", "text": f"Could you resend the attachment? {exc}"}, "attachment_error")

    started = monotonic()
    with tracing.observe("interpret-and-compile") as span:
        result = state.interpreter(
            text, DB_PATH, attachments=attachments, clarification=state.clarification,
            corrections=state.corrections, active_rules=state.rules,
        )
        span.update(output={"outcome": result["type"], "operation": result.get("change", {}).get("op")})
    metrics["interpretation_seconds"] = round(monotonic() - started, 3)
    if result["type"] != "proposal":
        if result["type"] in {"question", "data_gap"}:
            clarification = {"planner": text, "assistant": result["text"]}
            if pending_kind := result.pop("pending_kind", None):
                clarification["pending_kind"] = pending_kind
            state.clarification.append(clarification)
        else:
            state.clarification = []
        reason = {"question": "clarification_required", "data_gap": "missing_data", "decline": "interpreter_declined"}[result["type"]]
        if result["text"].startswith("OpenAI interpretation"):
            reason = "model_response_error"
        return respond(result, reason)

    change = result["change"]
    operation = change["op"]
    rule = None
    if operation == "add":
        rule = {"id": f"R{state.next_rule_id}", **change["rule"]}
        candidate_rules = [*state.rules, rule]
    elif operation == "replace":
        rule = {"id": change["rule_id"], **change["rule"]}
        candidate_rules = [rule if item["id"] == rule["id"] else item for item in state.rules]
    else:
        candidate_rules = [item for item in state.rules if item["id"] != change["rule_id"]]
    try:
        plan = solve_candidate(candidate_rules)
        started = monotonic()
        plan, kept_previous = keep_cheaper_plan(plan, state.plan, candidate_rules)
        metrics["fallback"] = {"kept": kept_previous, "seconds": round(monotonic() - started, 3)}
    except ValueError as exc:
        question = str(exc)
        state.clarification += [{"planner": text, "assistant": question}]
        return respond({"type": "question", "text": question}, "invalid_or_conflicting_rules")
    if "orders" not in plan:
        if plan["status"] == "INFEASIBLE" and state.rules and rule is not None:
            standalone = solve_candidate([rule], feasibility_only=True)
            if standalone["status"] in {"FEASIBLE", "OPTIMAL"}:
                active = " ".join(item["semantic_rule"]["source_text"] for item in state.rules)
                question = f"This conflicts with the active rules: {active} Which scope or target should change?"
                state.clarification += [{"planner": text, "assistant": question}]
                return respond({"type": "question", "text": question}, "active_rule_conflict")
            plan = standalone
        state.clarification = []
        reason = ("This rule is infeasible with the planning constraints."
                  if plan["status"] == "INFEASIBLE" else "The solver did not find a verified plan in time.")
        code = "infeasible" if plan["status"] == "INFEASIBLE" else "solver_inconclusive"
        return respond({"type": "decline", "text": reason}, code)

    choice = " The previous plan still satisfies the new rules and is cheaper." if kept_previous else ""
    if kept_previous and metrics["solves"][0]["status"] not in {"FEASIBLE", "OPTIMAL"}:
        choice = " The previous plan still satisfies the new rules and is the verified plan available."
    plan["explanation"] = f"{result['text']}{choice} {describe_plan_change(state.plan, plan)}"
    state.pending_proposal = (candidate_rules, plan, [*state.corrections, *result.get("corrections", [])], operation)
    state.clarification = []
    return respond({"type": "proposal", "text": f"{plan['explanation']} Approve to apply."}, "candidate_plan_ready")


def describe_plan_change(previous: dict, candidate: dict) -> str:
    def quantities(plan):
        return {
            (line["SupplierId"], line["ProductId"], line["WarehouseId"], line["OrderWeek"]): line["Quantity"]
            for line in plan["orders"]
        }

    before, after = quantities(previous), quantities(candidate)
    added = len(after.keys() - before.keys())
    removed = len(before.keys() - after.keys())
    resized = sum(before[key] != after[key] for key in before.keys() & after.keys())
    cost_delta = candidate["cost"] - previous["cost"]
    return (f"New order lines: {added} added, {removed} removed, {resized} resized. "
            f"Plan cost change: {cost_delta:+,.2f} euros.")


def handle_approve(state: State) -> dict:
    if state.pending_proposal is not None:
        state.rules, state.plan, state.corrections, operation = state.pending_proposal
        if operation == "add":
            state.next_rule_id += 1
        state.pending_proposal = None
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
        if self.path == "/":
            payload = (KIT / "app" / "chat.html").read_bytes()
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
            self.dispatch_post(body)

    def dispatch_post(self, body: dict) -> None:
        if self.path == "/reset":
            STATE.reset()
            self.reply({"status": "ok"})
        elif self.path == "/message":
            with tracing.observe("agnes-message", as_type="agent", session_id=STATE.session_id,
                                 trace_name="agnes-message", metadata={"active_rule_ids": [r["id"] for r in STATE.rules]}) as obs:
                reply = handle_message(STATE, body.get("text", ""), body.get("files") or [])
                obs.update(output={"outcome": reply["type"], "proposal_pending": STATE.pending_proposal is not None})
            tracing.flush()
            self.reply(reply)
        elif self.path == "/approve":
            with tracing.observe("agnes-approve", as_type="chain", session_id=STATE.session_id,
                                 trace_name="agnes-approve") as obs:
                plan = handle_approve(STATE)
                obs.update(output={"order_lines": len(plan["orders"]), "cost": plan["cost"],
                                   "active_rule_ids": [r["id"] for r in STATE.rules]})
            tracing.flush()
            self.reply(plan)
        else:
            self.reply({"error": "unknown path"}, 404)

    def log_message(self, format: str, *arguments) -> None:
        print(f"{self.command} {self.path}", flush=True)


def main(*, interpreter=interpret_message) -> None:
    STATE.interpreter = interpreter
    if not ORIGINAL_DB_PATH.exists():
        shutil.copyfile(DB_PATH, ORIGINAL_DB_PATH)
    print("Calculating the basic plan ...", flush=True)
    STATE.reset()
    print(f"Ready on port {PORT}.", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()

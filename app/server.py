"""The service of the final test: six JSON calls on port 8000.

    POST /message  -> LangGraph agent -> rule changes -> conflict checks and a solve -> proposal (kept pending)
                      | question | data_gap | decline
    POST /approve  -> make the checked proposal live: its rules and the plan solved for it
    GET  /plan, GET /rules, POST /reset, GET /health

For the planner (the final test uses none of these): GET / is the planner UI (app/web), GET /ui/state a read-only
view of the session for it, GET /ui/sample/<name> the example documents, GET /chat the plain chat (app/chat.html).
"""

import base64
import binascii
import json
import os
import shutil
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "planner")]
import planner  # noqa: E402
from agent import graph, tracing  # noqa: E402
from app import insights  # noqa: E402
from app.agent_trace import RunRecorder  # noqa: E402
from rules import compile as compile_rules, data_quality, engine, feasibility, registry  # noqa: E402

WEB = ROOT / "app" / "web"
WEB2 = ROOT / "app" / "web2"  # the second design of the planner UI, at /v2
SAMPLES = ROOT / "examples" / "documents"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8",
                 ".svg": "image/svg+xml", ".csv": "text/csv; charset=utf-8", ".pdf": "application/pdf",
                 ".eml": "text/plain; charset=utf-8"}  # shown in the browser, not downloaded

DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "data" / "db.sqlite"))
ORIGINAL_DB_PATH = DB_PATH.with_suffix(".original.sqlite")
PORT = int(os.environ.get("PORT", "8000"))
# Solver budget in deterministic time: same rules + same data -> same plan.
SOLVE_TIME = float(os.environ.get("SOLVE_TIME", "60"))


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
        # For the planner UI only: the steps of the message being handled, the last outcome and a log.
        self.run: dict | None = None
        self.runs = 0
        self.files: dict[str, bytes] = {}  # "<run>/<name>" -> the attachments of each message, to open them
        self.history_runs: dict[int, dict] = {}  # run id -> its steps, so every reply can show how it came about
        self.approved_runs: list[int] = []
        self.proposals: dict[int, dict] = {}  # run id -> the planner UI's view of the proposal it made, computed once
        self.last: dict | None = None
        self.approved: dict | None = None
        self.log: list[dict] = []

    def step(self, key: str, label: str, detail: str = "") -> None:
        """Start the next step of the current message (shown live in the planner UI)."""
        if self.run is None:
            return
        now = time.time()
        if self.run["steps"] and self.run["steps"][-1].get("ended") is None:
            self.run["steps"][-1]["ended"] = now
        self.run["steps"].append({"key": key, "label": label, "detail": detail, "started": now, "ended": None})

    def note(self, **result) -> None:
        """What the current step found, for the planner UI."""
        if self.run is not None and self.run["steps"]:
            self.run["steps"][-1].setdefault("result", {}).update(result)

    def reset(self) -> None:
        shutil.copyfile(ORIGINAL_DB_PATH, DB_PATH)
        self.data = planner.load_data(str(DB_PATH))
        self.issues = data_quality.scan(self.data)
        self.rules, self.pending, self.history, self.next_rule_number = [], None, [], 1
        self.run, self.last, self.approved, self.log = None, None, None, []
        self.runs, self.files, self.history_runs, self.approved_runs, self.proposals = 0, {}, {}, [], {}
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
    budget = budget or (1.5 * SOLVE_TIME if len(rules) >= 5 else SOLVE_TIME)
    with tracing.observe("cp-sat-solve", input={"rule_ids": [r["id"] for r in rules], "deterministic_time": budget,
                                                "hint": hint is not None}) as span:
        result = engine.solve(data, rules, budget, hint)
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
    state.step("conflicts", "Checked against active rules and capacity")
    findings = [f for f in feasibility.check(candidate, planning_data) if new_ids & set(f.rule_ids)]
    state.note(checked=[r["id"] for r in candidate], findings=[f.text for f in findings],
               conflict_with=[i for f in findings[:1] for i in f.rule_ids if i not in new_ids])
    if findings:
        return _conflict_reply(state, findings[0].rule_ids, new_ids, findings[0].text)

    # 2. Solve the whole candidate rule set.
    # Start from the current plan: a new rule usually changes only part of it.
    state.step("solve", "Solved the whole plan with every rule", "CP-SAT with " + (f"{len(candidate)} rules" if len(candidate) > 1 else "1 rule"))
    result = solve(state.data, candidate, hint=state.plan["orders"])
    state.note(status=result["status"], solver_status=result.get("solver_status"), seconds=result.get("seconds"),
               cost=result.get("cost"), lower_bound=result.get("lower_bound"), order_lines=len(result.get("orders", [])),
               rules=[r["id"] for r in candidate], budget=1.5 * SOLVE_TIME if len(candidate) >= 5 else SOLVE_TIME)
    if result["status"] != "feasible":
        state.step("alone", "Solved the new rule on its own", "Is the rule possible without the active rules?")
        alone = solve(state.data, new_rules, SOLVE_TIME / 2) if new_rules else {"status": "feasible"}
        state.note(status=alone["status"], seconds=alone.get("seconds"))
        reason = "the solver proved that no plan exists" if result["status"] == "infeasible" else \
            f"the solver found no plan within its time budget"
        if alone["status"] == "feasible" and len(candidate) > len(new_rules):
            others = [r["id"] for r in candidate if r["id"] not in new_ids]
            return _conflict_reply(state, others, new_ids, f"With all active rules together, {reason}.")
        return {"type": "decline", "text": f"I cannot apply this: {reason} for "
                + "; ".join(r["description"] for r in new_rules) + ". Please change the values or the scope."}

    explanation = explain(planning_data, new_rules, removed, state.plan["orders"], result["orders"], state.cost, result["cost"])
    notes = [note for rule in new_rules for note in compile_rules.data_notes(rule, state.data, state.issues)]
    state.pending = {"rules": candidate, "new": new_rules, "removed": removed,
                     "plan": {"orders": result["orders"], "explanation": explanation, "cost": result["cost"]},
                     "cost": result["cost"],
                     # for the planner UI: what the proposal changes compared with the live plan
                     "notes": notes, "solve": {k: result.get(k) for k in ("seconds", "solver_status", "lower_bound")},
                     "base_orders": state.plan["orders"], "base_cost": state.cost,
                     "run_id": state.run["id"] if state.run else None}
    if state.run:
        state.proposals[state.run["id"]] = _proposal_view(state.data, state.pending)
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
    state.runs += 1
    state.files.update({f"{state.runs}/{name}": content for name, content in attachments.items()})
    state.run = state.history_runs[state.runs] = {"id": state.runs, "text": text, "files": list(attachments), "started": time.time(), "steps": [],
                 "events": [], "ended": None}
    state.log.append({"role": "planner", "text": text, "files": list(attachments), "run": state.runs, "at": time.time()})
    reading = f"{len(attachments)} attachment(s)" if attachments else "no attachments"
    state.step("read", "Read the message and turned it into rule entries", f"{graph.MODEL}, {reading}")
    trace_input = {"text": text, "files": [{"name": name, "bytes": len(content)} for name, content in attachments.items()]}
    with tracing.observe("agnes-message", as_type="agent", input=trace_input, session_id=state.session_id,
                         trace_name="agnes-message", metadata={"active_rule_ids": [r["id"] for r in state.rules]}) as obs:
        try:
            reply, changes = graph.run(text, state.rules, str(DB_PATH), state.data, attachments, state.history,
                                       callbacks=[RunRecorder(state.run["events"])])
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
    _finish_run(state, reply)
    return reply


def _finish_run(state: State, reply: dict) -> None:
    run, now = state.run, time.time()
    if run is None:
        return
    if run["steps"] and run["steps"][-1].get("ended") is None:
        run["steps"][-1]["ended"] = now
    run["ended"] = now
    state.last = {"type": reply["type"], "text": reply["text"], "at": now, "run": run}
    state.log.append({"role": "agnes", "type": reply["type"], "text": reply["text"], "at": now, "run": run["id"],
                      "seconds": round(now - run["started"], 1)})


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
    proposal_run = (state.last or {}).get("run")  # the steps that led to the approved proposal
    state.last = {"type": "approved", "text": state.plan["explanation"], "at": time.time(), "run": proposal_run,
                  "new": [r["id"] for r in pending["new"]], "removed": [r["id"] for r in pending["removed"]]}
    state.approved = pending  # the UI shows what the approval changed until the next message
    state.approved_runs.append(pending.get("run_id"))
    state.log.append({"role": "planner", "type": "approved", "at": time.time(),
                      "text": "Approved " + ", ".join(r["id"] for r in pending["new"] + pending["removed"])})
    return state.plan


def ui_state(state: State) -> dict:
    """A read-only snapshot of the session for the planner UI. It never changes the state."""
    data = state.data
    live_data = registry.apply_data_changes(data, state.rules)
    view = {
        "model": graph.MODEL,
        "workspace": insights.workspace(data),
        "basic_cost": state.basic[1] if state.basic else None,
        "live": {"summary": insights.plan_summary(live_data, state.plan, state.cost),
                 "rules": [insights.rule_view(r, live_data) for r in state.rules],
                 "explanation": state.plan.get("explanation", "")},
        "issues": [{"entity": i.entity, "field": i.field, "text": i.text} for i in state.issues],
        "log": state.log[-60:],
        "runs": {run_id: run for run_id, run in state.history_runs.items()},
        "proposals": state.proposals,
        "approved_runs": state.approved_runs,
        "rule_count": len(state.rules),
        "last": state.last,
        "busy": state.run is not None and state.run.get("ended") is None,
        "run": state.run,
        "now": time.time(),
        "pending": None,
    }
    view["pending"] = _proposal_view(data, state.pending)
    if state.approved is not None:  # the last approval, so its reply in the chat can still show the impact
        view["approved"] = _proposal_view(data, state.approved)
    return view


def _proposal_view(data, proposal: dict | None) -> dict | None:
    if proposal is None or "base_orders" not in proposal:
        return None
    planning_data = registry.apply_data_changes(data, proposal["rules"])
    old_data = registry.apply_data_changes(data, [r for r in proposal["rules"] if r not in proposal["new"]]
                                           + proposal["removed"])
    scope = {p for rule in proposal["new"] + proposal["removed"]
             for p in registry.affected_products(rule, planning_data)}
    return {
        "run_id": proposal.get("run_id"),
        "new": [insights.rule_view(r, planning_data) for r in proposal["new"]],
        "removed": [insights.rule_view(r, old_data) for r in proposal["removed"]],
        "other_rules": [r["id"] for r in proposal["rules"] if r not in proposal["new"]],
        "notes": proposal.get("notes", []),
        "solve": proposal.get("solve", {}),
        "explanation": proposal["plan"]["explanation"],
        "compare": insights.compare(planning_data, proposal["base_orders"], proposal["plan"]["orders"],
                                    proposal["base_cost"], proposal["cost"], scope),
    }


STATE = State()


class Handler(BaseHTTPRequestHandler):
    def reply(self, body: dict, status: int = 200) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def send_file(self, folder: Path, name: str) -> None:
        """A file inside folder, never outside it (no '..' or absolute paths)."""
        path = (folder / name).resolve()
        if folder.resolve() not in path.parents or not path.is_file():
            self.reply({"error": "unknown path"}, 404)
            return
        payload = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        # The planner UI; the final test uses only the JSON calls below.
        if self.path == "/":
            self.send_file(WEB, "index.html")
        elif self.path.startswith("/web/"):
            self.send_file(WEB, self.path[len("/web/"):].split("?")[0])
        elif self.path.split("?")[0] in ("/v2", "/v2/"):
            self.send_file(WEB2, "index.html")
        elif self.path.startswith("/web2/"):
            self.send_file(WEB2, self.path[len("/web2/"):].split("?")[0])
        elif self.path == "/chat":
            self.send_file(ROOT / "app", "chat.html")
        elif self.path == "/ui/state":
            try:
                self.reply(ui_state(STATE))
            except Exception as error:  # the view must never break the service
                traceback.print_exc()
                self.reply({"error": str(error)}, 500)
        elif self.path == "/ui/samples":
            self.reply({"samples": sorted(p.name for p in SAMPLES.glob("*") if p.is_file())})
        elif self.path.startswith("/ui/sample/"):
            self.send_file(SAMPLES, unquote(self.path[len("/ui/sample/"):]))
        elif self.path.startswith("/ui/file/"):  # an attachment of an earlier message: /ui/file/<run>/<name>
            key = unquote(self.path[len("/ui/file/"):].split("?")[0])
            content = STATE.files.get(key)
            if content is None:
                self.reply({"error": "unknown file"}, 404)
            else:
                self.send_response(200)
                self.send_header("Content-Type", CONTENT_TYPES.get(Path(key).suffix.lower(), "application/octet-stream"))
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Content-Disposition", "inline")
                self.end_headers()
                self.wfile.write(content)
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
            elif self.path == "/ui/discard":  # the planner UI: drop the proposal, the live plan stays as it is
                if STATE.pending is not None:
                    STATE.pending = None
                    STATE.last = {"type": "discarded", "text": "Proposal discarded. The live plan did not change.",
                                  "at": time.time(), "run": None}
                    STATE.log.append({"role": "planner", "type": "discarded", "text": "Discarded the proposal",
                                      "at": time.time()})
                self.reply({"status": "ok"})
            else:
                self.reply({"error": "unknown path"}, 404)

    def log_message(self, format: str, *arguments) -> None:
        if not self.path.startswith(("/ui/state", "/web/", "/web2/")):  # the UI polls; keep the log readable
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

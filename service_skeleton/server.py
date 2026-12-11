"""Planning service with candidate solving and approval."""

import base64
import json
import os
import shutil
import sys
from threading import RLock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "planner"))
import planner  # noqa: E402
from interpreter import interpret_message  # noqa: E402
from interpreter.attachments import extract_attachment  # noqa: E402
from rules import apply_rules  # noqa: E402

DB_PATH = Path(os.environ.get("DB_PATH", KIT / "data" / "db.sqlite"))
# The original data, so that a reset can restore it.
ORIGINAL_DB_PATH = DB_PATH.with_suffix(".original.sqlite")
PORT = int(os.environ.get("PORT", "8000"))


class State:
    """All that the system remembers between calls."""

    def __init__(self):
        self.lock = RLock()
        self.rules = []
        self.corrections = []
        self.clarification = []
        self.pending_proposal = None
        self.plan = None
        self.basic_plan = None

    def reset(self):
        shutil.copyfile(ORIGINAL_DB_PATH, DB_PATH)
        self.rules, self.pending_proposal = [], None
        self.corrections, self.clarification = [], []
        # The plan without rules is always the same, so calculate it only one time.
        if self.basic_plan is None:
            self.basic_plan = calculate_plan(self.rules)
            if "orders" not in self.basic_plan:
                raise RuntimeError("Could not calculate the baseline plan")
        self.plan = self.basic_plan


def calculate_plan(rules: list) -> dict:
    data = planner.load_data(str(DB_PATH))
    model = planner.build_model(data)
    apply_rules(model, data, rules)
    return planner.solve(model, report_failure=True, wall_time=85)


def handle_message(state: State, text: str, files: list) -> dict:
    state.pending_proposal = None
    try:
        attachments = [
            extract_attachment(file["name"], base64.b64decode(file["content_base64"], validate=True))
            for file in files
        ]
    except (KeyError, ValueError) as exc:
        return {"type": "question", "text": f"Could you resend the attachment? {exc}"}

    result = interpret_message(
        text, DB_PATH, attachments=attachments, clarification=state.clarification,
        corrections=state.corrections,
    )
    if result["type"] != "proposal":
        if result["type"] in {"question", "data_gap"}:
            state.clarification += [{"planner": text, "assistant": result["text"]}]
        else:
            state.clarification = []
        return result

    rule = {"id": f"R{len(state.rules) + 1}", **result["change"]["rule"]}
    candidate_rules = [*state.rules, rule]
    plan = calculate_plan(candidate_rules)
    if "orders" not in plan:
        if plan["status"] == "INFEASIBLE" and state.rules:
            standalone = calculate_plan([rule])
            if "orders" in standalone:
                active = " ".join(item["semantic_rule"]["source_text"] for item in state.rules)
                question = f"This conflicts with the active rules: {active} Which scope or target should change?"
                state.clarification += [{"planner": text, "assistant": question}]
                return {"type": "question", "text": question}
            plan = standalone
        state.clarification = []
        reason = ("This rule is infeasible with the planning constraints."
                  if plan["status"] == "INFEASIBLE" else "The solver did not find a verified plan in time.")
        return {"type": "decline", "text": reason}

    plan["explanation"] = f"{result['text']} Plan cost changes by €{plan['cost'] - state.plan['cost']:,.2f}."
    state.pending_proposal = candidate_rules, plan, [*state.corrections, *result.get("corrections", [])]
    state.clarification = []
    return {"type": "proposal", "text": f"{plan['explanation']} Approve to apply."}


def handle_approve(state: State) -> dict:
    if state.pending_proposal is not None:
        state.rules, state.plan, state.corrections = state.pending_proposal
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
            self.dispatch_post(body)

    def dispatch_post(self, body: dict) -> None:
        if self.path == "/reset":
            STATE.reset()
            self.reply({"status": "ok"})
        elif self.path == "/message":
            self.reply(handle_message(STATE, body.get("text", ""), body.get("files", [])))
        elif self.path == "/approve":
            self.reply(handle_approve(STATE))
        else:
            self.reply({"error": "unknown path"}, 404)

    def log_message(self, format: str, *arguments) -> None:
        print(f"{self.command} {self.path}", flush=True)


def main() -> None:
    if not ORIGINAL_DB_PATH.exists():
        shutil.copyfile(DB_PATH, ORIGINAL_DB_PATH)
    print("Calculating the basic plan ...", flush=True)
    STATE.reset()
    print(f"Ready on port {PORT}.", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()

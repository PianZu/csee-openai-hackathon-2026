"""Measure the closure bug that the Langfuse traces of ex-07 and ex-08 showed, before and after the prompt fix.

    python demo/langfuse/closure_ab.py [--runs 3] [--variant before|after|both]

In those traces the interpreter turned "Do not order from X in weeks 2 to 4" into weeks {weeks: [2,3,4],
complement: true}: a rule that blocks every OTHER week. This script sends the example cases' closure messages
(and two "only in weeks" controls, where complement must stay true) through the real LangGraph interpreter,
several times each, with the current prompt ("before") and with the extra closure line ("after").
Only the interpreter runs (no solver), each call is traced to Langfuse in its own session
(closure-ab-before / closure-ab-after), and the counts go to demo/build/langfuse/closure_ab.json.
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "planner")]
import planner  # noqa: E402
from agent import graph, tracing  # noqa: E402

DB = Path(__import__("os").environ.get("DB_PATH", ROOT / "data" / "db.sqlite"))
OUT = ROOT / "demo" / "build" / "langfuse" / "closure_ab.json"

ANCHOR = '{every: 2, start_week: 1, complement: true}.'
FIX = (' A closure ("Do not order from X in weeks A", "X is closed in\n'
       '  weeks A") = max_units 0 with weeks {weeks: A}, complement null: complement is only for "only in" wording.')
MARK = "A closure (\"Do not order from X"  # present once the fix is in agent/graph.py

# (case, message, attachment, complement the rule must have)
MESSAGES = [
    ("ex-07", "Do not order from Castorella Alimentos in weeks 2 to 4.", None, False),
    ("ex-08", "Please read this thread with Brenkhof and make sure the plan follows what they wrote.", "brenkhof_thread.eml", False),
    ("ex-16", "Siamelle Naturals closes for a stock count. Do not order from them in weeks 3, 4 and 5.", None, False),
    ("ex-02", "Wiszelka Partners moves to a new factory. Do not order anything from them in weeks 4, 5 and 6.", None, False),
    ("ex-16", "Order from Castorella Alimentos only in weeks 1, 3, 5, 7, 9 and 11, except for products with less than 5 days of stock.", None, True),
    ("ex-04", "Order from Brenkhof Produktion only every second week, starting in week 1, except for products with less than 10 days of stock.", None, True),
]


def one(variant: str, k: int, msg, data) -> dict:
    case, text, attachment, want = msg
    files = {attachment: (ROOT / "examples" / "documents" / attachment).read_bytes()} if attachment else {}
    with tracing.observe("closure-ab", as_type="agent", input={"text": text, "variant": variant},
                         session_id=f"closure-ab-{variant}", trace_name=f"closure-ab-{variant}") as obs:
        reply, changes = graph.run(text, [], str(DB), data, files, [])
        line = [r for r in changes.get("add", []) if r.get("type") == "line_limit"]
        weeks = (line[0].get("intent") or {}).get("weeks") or {} if line else {}
        got = bool(weeks.get("complement"))
        ok = bool(line) and got == want
        obs.update(output={"reply_type": reply["type"], "weeks": weeks, "correct": ok},
                   level="DEFAULT" if ok else "WARNING")
    return {"variant": variant, "case": case, "text": text, "want_complement": want, "complement": got,
            "found_rule": bool(line), "correct": ok, "reply": reply["type"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--variant", default="both")
    args = ap.parse_args()
    data = planner.load_data(str(DB))
    original = graph.SYSTEM_PROMPT
    assert ANCHOR in original, "prompt anchor not found"
    results = []
    for variant in (["before", "after"] if args.variant == "both" else [args.variant]):
        fixed = MARK in original
        if variant == "after":
            graph.SYSTEM_PROMPT = original if fixed else original.replace(ANCHOR, ANCHOR + FIX)
        else:
            graph.SYSTEM_PROMPT = original.replace(ANCHOR + FIX, ANCHOR) if fixed else original
            assert MARK not in graph.SYSTEM_PROMPT
        jobs = [(variant, k, m) for k in range(args.runs) for m in MESSAGES]
        with ThreadPoolExecutor(6) as pool:
            res = list(pool.map(lambda j: one(j[0], j[1], j[2], data), jobs))
        results += res
        closures = [r for r in res if not r["want_complement"]]
        controls = [r for r in res if r["want_complement"]]
        print(f"{variant:6}  closures inverted: {sum(not r['correct'] for r in closures)}/{len(closures)}   "
              f"'only in' controls wrong: {sum(not r['correct'] for r in controls)}/{len(controls)}")
        for r in res:
            if not r["correct"]:
                print(f"    wrong: {r['case']} complement={r['complement']} rule={r['found_rule']}  {r['text'][:60]}")
    graph.SYSTEM_PROMPT = original
    tracing.flush()
    OUT.write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()

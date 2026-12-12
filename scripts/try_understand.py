"""Run the understand step on the first turn of each example case and compare with the case.

Usage: python -m scripts.try_understand [--case ex-05] [--reworded] [--verify]
Needs OPENAI_API_KEY. Prints one JSON line per case.
With --reworded, also runs each variant in tests_core/reworded.json and reports whether it gives the
same outcome, issue codes, checks and data changes as the original wording.
With --verify, also runs the verify step on each reading and reports its findings (each is a possible
false flag when the reading is right).
"""

import argparse
import base64
import concurrent.futures
import json
import pathlib

from app import config, data_audit, dataset, ingest, llm, understand, verify
from app.rules import engine
from tests_core import test_golden

ROOT = pathlib.Path(__file__).resolve().parents[1]
VERIFY = {"on": False}


def _files(turn: dict) -> list[dict]:
    files = []
    for name in turn.get("files", []):
        raw = (ROOT / "examples" / "documents" / name).read_bytes()
        files.append({"name": name, "content_base64": base64.b64encode(raw).decode()})
    return files


def run_case(client: llm.Llm, data: dict, findings: list, case: dict, say: str | None = None) -> dict:
    turn = case["turns"][0]
    documents, _ = ingest.read_files(_files(turn))
    result = understand.understand(client, data, [], [], say or turn["say"], documents)
    row = {"case": case["id"], "expect": turn["expect"], "outcome": result.outcome, "reason": result.reason}
    row["rules"] = [proposed.rule.model_dump(exclude_defaults=True) for proposed in result.add]
    if VERIFY["on"] and result.outcome == "rules" and result.add:
        verdict = verify.verify(client, data, [], [], say or turn["say"], documents, result, findings)
        row["verify"] = verdict.findings()
    expected = turn.get("after_approval")
    if result.outcome == "rules" and result.add:
        try:
            program = engine.compile_rules(data, [(f"N{i}", p.rule) for i, p in enumerate(result.add)], findings)
        except engine.CompileError as error:
            row["compile_error"] = str(error)
            return row
        row["issues"] = [
            f"{issue.code}: {issue.message}" for rule_id in program.order for issue in program.issues(rule_id)
        ]
        row["signature"] = _signature(program)
        if expected:
            wanted = [
                test_golden.normalize(check)
                for rule in expected["rules"]
                if rule["rule"] in expected["new_rules"]
                for check in rule["checks"]
            ]
            produced = [
                test_golden.normalize(check) for rule_id in program.order for check in program.compiled[rule_id].checks
            ]
            key = lambda check: json.dumps(check, sort_keys=True)  # noqa: E731
            row["checks_match"] = sorted(produced, key=key) == sorted(wanted, key=key)
            row["data_match"] = (program.data_changes or {}) == (expected.get("data_changes") or {})
    return row


def _signature(program: engine.Program) -> str:
    """Everything that decides the plan, independent of rule ids and wording."""
    checks = sorted(
        json.dumps(test_golden.normalize(check), sort_keys=True)
        for rule_id in program.order
        for check in program.compiled[rule_id].checks
    )
    issues = sorted({issue.code for rule_id in program.order for issue in program.issues(rule_id)})
    return json.dumps({"checks": checks, "data": program.data_changes or {}, "issues": issues}, sort_keys=True)


def run_reworded(client: llm.Llm, data: dict, findings: list, case: dict, variants: list[str]) -> dict:
    original = run_case(client, data, findings, case)
    rows = []
    for say in variants:
        row = run_case(client, data, findings, case, say)
        same = row["outcome"] == original["outcome"] and row.get("signature") == original.get("signature")
        rows.append({"say": say, "outcome": row["outcome"], "same": same, "reason": row["reason"],
                     "verify": row.get("verify", [])})
    return {"case": case["id"], "original": original["outcome"], "verify": original.get("verify", []), "variants": rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case")
    parser.add_argument("--reworded", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    VERIFY["on"] = args.verify
    settings = config.load()
    client = llm.Llm(settings)
    data = dataset.load(str(settings.db_path))
    findings = data_audit.audit_path(str(settings.db_path))
    cases = [case for name, case in test_golden.CASES.items() if not args.case or name == args.case]
    if args.reworded:
        variants = json.loads((ROOT / "tests_core" / "reworded.json").read_text())
        cases = [case for case in cases if case["id"] in variants]
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            for row in pool.map(lambda case: run_reworded(client, data, findings, case, variants[case["id"]]), cases):
                print(json.dumps(row, ensure_ascii=False), flush=True)
        return
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for row in pool.map(lambda case: run_case(client, data, findings, case), cases):
            print(json.dumps(row, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

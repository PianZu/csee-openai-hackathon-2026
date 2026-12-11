"""Run the understand step on the first turn of each example case and compare with the case.

Usage: python -m scripts.try_understand [--case ex-05]
Needs OPENAI_API_KEY. Prints one JSON line per case.
"""

import argparse
import base64
import concurrent.futures
import json
import pathlib

from app import config, data_audit, dataset, ingest, llm, understand
from app.rules import engine
from tests_core import test_golden

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _files(turn: dict) -> list[dict]:
    files = []
    for name in turn.get("files", []):
        raw = (ROOT / "examples" / "documents" / name).read_bytes()
        files.append({"name": name, "content_base64": base64.b64encode(raw).decode()})
    return files


def run_case(client: llm.Llm, data: dict, findings: list, case: dict) -> dict:
    turn = case["turns"][0]
    documents, _ = ingest.read_files(_files(turn))
    result = understand.understand(client, data, [], [], turn["say"], documents)
    row = {"case": case["id"], "expect": turn["expect"], "outcome": result.outcome, "reason": result.reason}
    row["rules"] = [proposed.rule.model_dump(exclude_defaults=True) for proposed in result.add]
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case")
    args = parser.parse_args()
    settings = config.load()
    client = llm.Llm(settings)
    data = dataset.load(str(settings.db_path))
    findings = data_audit.audit_path(str(settings.db_path))
    cases = [case for name, case in test_golden.CASES.items() if not args.case or name == args.case]
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for row in pool.map(lambda case: run_case(client, data, findings, case), cases):
            print(json.dumps(row, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

"""Print what the finder sees in the planner log.

Run: python -m app.mining [--log path] [--json]
"""

import argparse

from app import config, dataset
from app.mining import discover, log


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", default=str(log.DEFAULT_LOG))
    parser.add_argument("--json", action="store_true", help="Print the full result as JSON.")
    args = parser.parse_args()
    data = dataset.load(str(config.load().db_path))
    result = discover.discover_file(args.log, data)
    if args.json:
        print(result.model_dump_json(indent=2, exclude_defaults=True))
        return
    print(f"{result.rows} rows, {result.changed_or_rejected} changed or rejected, {result.explained} explained by a pattern.\n")
    for found in result.discoveries:
        effect = f"affects {', '.join(map(str, found.plan_weeks))}" if found.affects_plan else "outside the plan"
        print(f"[{found.id}] {found.title}  ({found.evidence.support} for, {found.evidence.against} against; {effect})")
        print(f"  rule: {found.rule.model_dump_json(exclude_defaults=True)}")
        print(f"  evidence: {found.evidence.summary}")
        for extra in (found.note, found.question):
            if extra:
                print(f"  {extra}")
        print()
    print("One-offs (no rule):")
    for one_off in result.one_offs:
        print(f"  {one_off.label}: {one_off.reason}")


if __name__ == "__main__":
    main()

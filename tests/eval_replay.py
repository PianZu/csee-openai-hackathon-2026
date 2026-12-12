"""Opt-in solver cache for the local eval service."""

import hashlib
import json
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]


def replay_solver(solve, database: Path, directory: Path, version: str):
    """Cache conclusive solves and preserve original plan and timing metadata."""
    directory.mkdir(parents=True, exist_ok=True)

    def replay(
        rules: list, *, feasibility_only: bool = False, previous_orders: list[dict] | None = None,
    ) -> dict:
        started = monotonic()
        key = {
            "version": version,
            "database": hashlib.sha256(database.read_bytes()).hexdigest(),
            "rules": [
                {"constraints": rule["constraints"], "overrides": rule.get("overrides", [])}
                for rule in rules
            ],
            "feasibility_only": feasibility_only,
            "previous_orders": None if feasibility_only else previous_orders,
        }
        digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
        path = directory / f"{digest}.json"
        try:
            entry = json.loads(path.read_text())
            result = entry["result"]
            original_seconds = entry["original_seconds"]
            hit = True
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            result = solve(rules, feasibility_only=feasibility_only, previous_orders=previous_orders)
            original_seconds = round(monotonic() - started, 3)
            hit = False
            if result["status"] in {"FEASIBLE", "OPTIMAL", "INFEASIBLE"}:
                with NamedTemporaryFile(mode="w", dir=directory, delete=False) as output:
                    json.dump({"result": result, "original_seconds": original_seconds}, output)
                Path(output.name).replace(path)
        print(json.dumps({
            "event": "eval_solver_cache",
            "hit": hit,
            "mode": "feasibility" if feasibility_only else "optimization",
            "status": result["status"],
            "cost_eur": result.get("cost"),
            "lower_bound_eur": result.get("lower_bound"),
            "original_solver_seconds": result.get("seconds"),
            "original_elapsed_seconds": original_seconds,
            "current_elapsed_seconds": round(monotonic() - started, 3),
        }), flush=True)
        return result

    return replay


def main(directory: Path) -> None:
    sys.path[:0] = [str(ROOT / "legacy"), str(ROOT)]
    import ortools
    from agent.workflow import interpret
    from service_skeleton import server

    fingerprint = hashlib.sha256(ortools.__version__.encode())
    for name in ("planner/planner.py", "planner/rules.py", "service_skeleton/server.py"):
        fingerprint.update((ROOT / name).read_bytes())
    server.calculate_plan = replay_solver(
        server.calculate_plan, server.DB_PATH, directory, fingerprint.hexdigest(),
    )
    server.main(interpreter=interpret)


if __name__ == "__main__":
    main(Path(sys.argv[1]))

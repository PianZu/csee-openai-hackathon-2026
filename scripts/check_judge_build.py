"""Checks of the judge build, used by scripts/check_judge_build.sh. No model key or call.

    python scripts/check_judge_build.py image          # in the image: imports, files, no secrets
    python scripts/check_judge_build.py http URL DB    # running container: UI, data, a finding
"""

import importlib
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_FILES = [
    "data/db.sqlite",
    "app/reference/countries.json",
    "bonus/a_planner_changes/suggestion_log.csv",
    "app/web/index.html",
    "app/web/app.js",
    "app/web/app.css",
]
SECRET_NAMES = re.compile(
    r"^(\.env(\..*)?|.*\.pem|.*\.key|\.key-file|id_rsa.*|credentials.*\.json)$")
PROPOSE_TIMEOUT = 280


class CheckError(Exception):
    """A check of the judge build failed."""


def fail(message: str) -> None:
    """Stops the check with a readable message."""
    raise CheckError(message)


def check_image() -> None:
    """Runs inside the image: the entry module imports and the files the service needs exist."""
    sys.path.insert(0, str(ROOT))
    importlib.import_module("app.main")

    missing = [name for name in REQUIRED_FILES if not (ROOT / name).is_file()]
    fonts = list((ROOT / "app/web/fonts").glob("*.woff2"))
    samples = [p for p in (ROOT / "examples/documents").glob("*") if p.is_file()]
    if missing:
        fail(f"missing in the image: {missing}")
    if not fonts or not samples:
        fail(f"fonts ({len(fonts)}) or sample documents ({len(samples)}) missing in the image")
    secrets = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*")
               if p.is_file() and SECRET_NAMES.match(p.name)]
    if secrets:
        fail(f"files that look like secrets are in the image: {secrets}")
    print(f"image: imports ok, {len(REQUIRED_FILES)} files, {len(fonts)} fonts, "
          f"{len(samples)} samples, no secret files")


def request(url: str, body: dict | None = None,
            timeout: float = 30) -> tuple[int, str, bytes]:
    """GET, or POST with a JSON body; returns status, content type and body, also for errors."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    method = "GET" if body is None else "POST"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", ""), error.read()


def get_json(url: str, body: dict | None = None, timeout: float = 30) -> dict:
    """Requests JSON and fails on any status other than 200."""
    status, _, content = request(url, body, timeout)
    if status != 200:
        fail(f"{url}: HTTP {status}: {content[:200]!r}")
    return json.loads(content)


def expect_type(base: str, path: str, wanted: str) -> bytes:
    """Fetches a non-empty file with the wanted content type."""
    status, content_type, content = request(base + path)
    if status != 200 or not content_type.startswith(wanted) or not content:
        fail(f"{path}: HTTP {status}, {content_type!r}, {len(content)} bytes, wanted {wanted}")
    return content


def check_ui(base: str) -> None:
    """The page, its assets and fonts, the UI state and the sample documents load."""
    page = expect_type(base, "/", "text/html").decode()
    assets = re.findall(r'(?:href|src)="(/web/[^"]+)"', page)
    if not assets:
        fail("/ links no /web/ assets")
    fonts = []
    for asset in assets:
        wanted = "text/css" if asset.endswith(".css") else "text/javascript"
        content = expect_type(base, asset, wanted).decode()
        fonts += re.findall(r"url\((/web/[^)]+\.woff2)\)", content)
    for font in sorted(set(fonts)):
        expect_type(base, font, "font/woff2")
    state = get_json(base + "/ui/state")
    if not state.get("workspace"):
        fail("/ui/state has no workspace")
    samples = get_json(base + "/ui/samples")["samples"]
    if not samples:
        fail("/ui/samples is empty")
    status, _, content = request(f"{base}/ui/sample/{samples[0]}")
    if status != 200 or not content:
        fail(f"/ui/sample/{samples[0]}: HTTP {status}")
    print(f"ui: page, {len(assets)} assets, {len(set(fonts))} fonts, state, {len(samples)} samples")


def supplier_lines(db: Path, orders: list[dict], supplier_name: str) -> list[int]:
    """Quantities of the plan lines bought from one supplier."""
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as connection:
        rows = connection.execute("SELECT Id, Name FROM Supplier").fetchall()
    ids = [supplier_id for supplier_id, name in rows if name == supplier_name]
    if len(ids) != 1:
        fail(f"supplier {supplier_name!r} not found once in the database")
    return [order["Quantity"] for order in orders if order["SupplierId"] == ids[0]]


def rounding_finding(base: str) -> tuple[dict, str, int]:
    """The first actionable rounding finding, with its supplier name and order multiple."""
    found = get_json(base + "/discoveries")
    if not found.get("available") or not found.get("discoveries"):
        fail("/discoveries has no findings")
    rounding = [f for f in found["discoveries"]
                if f.get("pattern") == "rounding" and f.get("affects_plan")]
    if not rounding:
        fail("no actionable rounding finding")
    rule = rounding[0].get("rule") or {}
    names = (rule.get("suppliers") or {}).get("names") or []
    multiple = (rule.get("params") or {}).get("multiple")
    if len(names) != 1 or not multiple:
        fail(f"cannot read supplier and multiple from finding {rounding[0]['id']!r}")
    return rounding[0], names[0], int(multiple)


def check_finding(base: str, db: Path) -> None:
    """Proposes a rounding finding, then approves it, then resets.

    Nothing changes before approval, the rule holds after it and reset restores the start.
    """
    plan0, rules0 = get_json(base + "/plan"), get_json(base + "/rules")
    if not plan0["orders"]:
        fail("/plan has no orders")
    finding, supplier, multiple = rounding_finding(base)

    started = time.perf_counter()
    propose_url = f"{base}/discoveries/{finding['id']}/propose"
    reply = get_json(propose_url, {}, timeout=PROPOSE_TIMEOUT)
    if reply.get("type") != "proposal":
        fail(f"propose: reply {reply.get('type')!r}: {reply.get('text', '')[:200]}")
    if get_json(base + "/plan") != plan0 or get_json(base + "/rules") != rules0:
        fail("the live plan or rules changed before approval")
    get_json(base + "/approve", {})
    plan1, rules1 = get_json(base + "/plan"), get_json(base + "/rules")
    if len(rules1["rules"]) != len(rules0["rules"]) + 1:
        fail("approval did not add exactly one rule")
    quantities = supplier_lines(db, plan1["orders"], supplier)
    if not quantities or any(q % multiple for q in quantities):
        fail(f"{supplier} lines are not all multiples of {multiple}: {quantities[:10]}")
    get_json(base + "/reset", {})
    if get_json(base + "/plan") != plan0 or get_json(base + "/rules") != rules0:
        fail("reset did not restore the start plan and rules")
    print(f"finding: {finding['id']} proposed in {time.perf_counter() - started:.0f} s; "
          "unchanged before approval; "
          f"{len(quantities)} {supplier} lines are multiples of {multiple} after approval; "
          "reset restores the start")


def main() -> None:
    """Runs the image or the HTTP checks."""
    try:
        if sys.argv[1:2] == ["image"]:
            check_image()
        elif sys.argv[1:2] == ["http"] and len(sys.argv) == 4:
            base = sys.argv[2].rstrip("/")
            check_ui(base)
            check_finding(base, Path(sys.argv[3]))
        else:
            raise SystemExit(__doc__)
    except CheckError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

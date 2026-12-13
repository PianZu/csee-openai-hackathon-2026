"""Record the service's answers once, then play them back for demo recordings, without waiting for the solver.

    python demo/v5/replay.py capture [--upstream http://localhost:8013] [--port 8014]   # a proxy: pass through, write down
    python demo/v5/replay.py serve [--port 8014] [--speed 0.04]                          # play the recording back

capture: a proxy in front of the real service (demo/v5/serve.sh). Every call goes through unchanged; the POST calls,
their answers and every new /ui/state snapshot are appended to demo/v5/replay.jsonl (line by line, so a
recording that stops halfway is kept; a new capture starts a new file). Point record_app.py at the proxy instead of the service.

serve: a stand-in for the service that plays the recording back. The page itself (/ and /web/*) and the sample
documents come live from app/web and examples/documents, so a new look of the UI shows up at once. Only the answers of
the service are old: every POST must come in the same order as in the recording (record_app.py does that), and the time
Agnes worked is played as a time-lapse (--speed 0.04: 400 s of solving take 16 s, never less than 2 s or more than
20 s). The step timer on the page runs with it. A UI change that needs new data from the service needs a new capture.

No numbers are made up: everything the page shows comes from the real run that was captured.
"""
import base64
import hashlib
import json
import mimetypes
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "app" / "web"
SAMPLES = ROOT / "examples" / "documents"
FILE = ROOT / "demo" / "v5" / "replay.jsonl"  # kept in git, so the whole team can play it back
TYPES = {".eml": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8",
         ".woff2": "font/woff2", ".pdf": "application/pdf", ".svg": "image/svg+xml", ".json": "application/json"}
LIVE = ("/", "/web/", "/ui/samples", "/ui/sample/")  # served from the files on disk, also while capturing


def arg(name: str, default: str) -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def is_live(path: str) -> bool:
    return path == "/" or any(path.startswith(p) for p in LIVE[1:])


class Base(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):  # quiet
        pass

    def send(self, status: int, body: bytes, ctype: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def live(self, path: str) -> bool:
        """The page and the sample documents, from disk."""
        path = path.split("?")[0]
        if path == "/ui/samples":
            names = sorted(p.name for p in SAMPLES.glob("*") if p.is_file())
            self.send(200, json.dumps({"samples": names}).encode())
            return True
        folder, name = (WEB, "index.html") if path == "/" else (WEB, path[5:]) if path.startswith("/web/") else \
            (SAMPLES, urllib.request.unquote(path[len("/ui/sample/"):])) if path.startswith("/ui/sample/") else (None, None)
        if folder is None:
            return False
        file = (folder / name).resolve()
        if folder.resolve() not in file.parents or not file.is_file():
            self.send(404, b'{"detail": "not found"}')
            return True
        ctype = TYPES.get(file.suffix.lower()) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self.send(200, file.read_bytes(), ctype)
        return True


# ---------------------------------------------------------------- capture

class Recording:
    def __init__(self):
        self.lock = threading.Lock()
        self.last_state = None
        self.last_get: dict[str, str] = {}
        FILE.parent.mkdir(parents=True, exist_ok=True)
        self.out = FILE.open("w")

    def write(self, kind: str, entry: dict):
        self.out.write(json.dumps({"kind": kind, **entry}) + "\n")
        self.out.flush()

    def state(self, t: float, snap: dict):
        key = hashlib.sha1(json.dumps({k: v for k, v in snap.items() if k != "now"}, sort_keys=True).encode()).hexdigest()
        with self.lock:
            if key == self.last_state:
                return
            self.last_state = key
            self.write("state", {"t": t, "snap": snap})

    def get(self, t: float, path: str, status: int, ctype: str, body: bytes):
        key = hashlib.sha1(body).hexdigest()
        with self.lock:
            if self.last_get.get(path) == key:
                return
            self.last_get[path] = key
            self.write("get", {"t": t, "path": path, "status": status, "ctype": ctype,
                               "body": base64.b64encode(body).decode()})

    def post(self, entry: dict):
        with self.lock:
            self.write("post", entry)
        print(f"  POST {entry['path']:42} {entry['t1'] - entry['t0']:6.1f}s  {entry['status']}", flush=True)


def capture():
    upstream = arg("--upstream", "http://localhost:8013")
    rec = Recording()

    class Proxy(Base):
        def forward(self, method: str, data: bytes | None):
            req = urllib.request.Request(upstream + self.path, data=data, method=method,
                                         headers={"Content-Type": self.headers.get("Content-Type", "application/json")})
            try:
                with urllib.request.urlopen(req, timeout=1200) as r:
                    return r.status, r.headers.get("Content-Type", "application/json"), r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.headers.get("Content-Type", "application/json"), e.read()

        def do_GET(self):
            if self.live(self.path):
                return
            status, ctype, body = self.forward("GET", None)
            t = time.time()
            path = self.path.split("?")[0]
            if path == "/ui/state" and status == 200:
                rec.state(t, json.loads(body))
            elif status == 200:
                rec.get(t, path, status, ctype, body)
            self.send(status, body, ctype)

        def do_POST(self):
            data = self.body()
            t0 = time.time()
            status, ctype, body = self.forward("POST", data or b"{}")
            t1 = time.time()
            rec.post({"path": self.path, "request": data.decode() or "{}", "t0": t0, "t1": t1, "status": status,
                      "ctype": ctype, "body": body.decode()})
            self.send(status, body, ctype)

    port = int(arg("--port", "8014"))
    print(f"capture: proxy on :{port} -> {upstream}, writing {FILE.relative_to(ROOT)}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Proxy).serve_forever()


# ---------------------------------------------------------------- serve

class Player:
    """Maps the time of the replay onto the time of the recording."""

    def __init__(self, data: dict, speed: float):
        self.posts, self.states, self.gets = data["posts"], data["states"], data["gets"]
        self.speed = speed
        self.lock = threading.Lock()
        # Start right after the first reset of the recording (the page then shows the fresh start)
        first = next((i for i, p in enumerate(self.posts) if p["path"] == "/reset"), None)
        self.next = first + 1 if first is not None else 0  # index of the next POST we expect
        start = self.posts[first]["t1"] if first is not None else self.states[0]["t"]
        self.anchor = (start, time.time(), 1.0)  # (recorded time, replay time, rate)
        self.limit = self.posts[self.next]["t0"] - 0.05 if self.next < len(self.posts) else float("inf")

    def rec_now(self) -> float:
        with self.lock:
            t_rec, t_play, rate = self.anchor
            return min(t_rec + (time.time() - t_play) * rate, self.limit)

    def state(self) -> dict:
        t = self.rec_now()
        snap = self.states[0]["snap"]
        for s in self.states:
            if s["t"] <= t:
                snap = s["snap"]
            else:
                break
        return {**snap, "now": t}

    def get(self, path: str):
        # A list the page loads right after a POST was written down a few milliseconds after that POST ended: look
        # a little ahead, or the page gets the list from before the POST.
        t = self.rec_now() + 0.5
        found = None
        for g in self.gets:
            if g["path"] == path and (g["t"] <= t or found is None):
                found = g
        return found

    def post(self, path: str):
        """The recorded POST for this call, after its time-lapse; None if the recording has no such call next."""
        with self.lock:
            k = next((i for i in range(self.next, len(self.posts)) if self.posts[i]["path"] == path), None)
            if k is None and path == "/reset":
                k = next((i for i, p in enumerate(self.posts) if p["path"] == "/reset"), None)
            if k is None:
                return None
            p = self.posts[k]
            real = p["t1"] - p["t0"]
            wait = min(20.0, max(2.0, real * self.speed)) if real > 1.5 else real
            self.anchor = (p["t0"], time.time(), real / wait if wait else 1.0)
            self.limit = p["t1"]
            self.next = k + 1
        time.sleep(wait)
        with self.lock:
            following = self.posts[k + 1]["t0"] if k + 1 < len(self.posts) else float("inf")
            self.anchor = (p["t1"], time.time(), 1.0)
            self.limit = following - 0.05
        print(f"  POST {path:42} played {wait:4.1f}s (was {real:5.1f}s)", flush=True)
        return p


def serve():
    if not FILE.exists():
        sys.exit(f"No recording at {FILE.relative_to(ROOT)}: run 'capture' first.")
    data = {"post": [], "state": [], "get": []}
    for line in FILE.read_text().splitlines():
        if line.strip():
            entry = json.loads(line)
            data[entry.pop("kind")].append(entry)
    player = Player({"posts": data["post"], "states": data["state"], "gets": data["get"]}, float(arg("--speed", "0.04")))

    class Fake(Base):
        def do_GET(self):
            if self.live(self.path):
                return
            path = self.path.split("?")[0]
            if path == "/health":
                return self.send(200, b'{"status": "ok"}')
            if path == "/ui/state":
                return self.send(200, json.dumps(player.state()).encode())
            g = player.get(path)
            if g is None and path.startswith("/ui/file/"):  # an attachment that was not opened while capturing
                name = urllib.request.unquote(path.rsplit("/", 1)[1])
                if (SAMPLES / name).is_file():
                    return self.live("/ui/sample/" + name)
            if g is None:
                return self.send(404, json.dumps({"detail": f"{path} is not in the recording"}).encode())
            self.send(g["status"], base64.b64decode(g["body"]), g["ctype"])

        def do_POST(self):
            self.body()
            p = player.post(self.path)
            if p is None:
                print(f"  POST {self.path} is not next in the recording", flush=True)
                return self.send(409, json.dumps({"detail": f"{self.path} is not next in the recording"}).encode())
            self.send(p["status"], p["body"].encode(), p["ctype"])

    port = int(arg("--port", "8014"))
    print(f"serve: replay on :{port} ({len(player.posts)} calls, {len(player.states)} states), page live from app/web", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Fake).serve_forever()


if __name__ == "__main__":
    {"capture": capture, "serve": serve}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()

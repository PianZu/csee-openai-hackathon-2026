"""Cut the main demo (video 4): the app demo of the v3 recording (same beats as v1, the current /v2 app with its
camera), the v3 voice (ElevenLabs v3 "Liam"), and short typed text cards in the style of v2 between the beats.

    python demo/v4/voice.py      # the two new intro sentences
    python demo/v4/make.py       # needs demo/build/v3/app.mp4 + app.marks.json and demo/build/v3/voice

Each app beat is fitted to its sentence: clicks and typing run at most 1.6x, the stretches where Agnes was working
(the steps popping up) are sped up. A sentence can be anchored to a logged event, so "One click" lands on the click.
Cards are rendered frame by frame from demo/v4/card.html with Playwright and dissolve from and into the app.
Voice and sound effects are mixed in one track, the music bed goes under it, loudness -16 LUFS.
Writes demo/out/v4-agnes-demo.mp4 and .srt (1920 x 1080, 30 fps). Intermediate files: demo/build/v4.
"""
import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
import make as cut  # noqa: E402
import sfx  # noqa: E402

BUILD = DEMO / "build" / "v4"
V3 = DEMO / "build" / "v3"
OUT = DEMO / "out"
FPS, RATE = 30, 48000
MAX_ACTIVE = 1.6    # clicks and typing never faster than this
WAIT_MIN = 2.0      # a stretch where Agnes works lasts at least this long in the cut (the steps must be seen)
LEAD, TAIL = 0.3, 0.5
TYPE_START, TYPE_SPEED, FADE = 0.38, 0.034, 0.35

# Voice pieces: (id, source wav, from s, to s, text). The v3 clips are cut at word gaps (word times in its manifest).
PIECES = {
    "i1": ("v4:i1", None, None, "Every purchase plan follows rules. Days of stock, a closed supplier, a warehouse at forty percent."),
    "i2": ("v4:i2", None, None, "Agnes learns them in plain words. And nothing goes live until the planner approves."),
    "d1": ("v3:d1", None, None, "Here's Agnes. We attach the new policy and ask it to apply the stock rules."),
    "d2": ("v3:d2", None, None, "Every step pops up live. It reads the PDF, writes the rule as data, matches it to the database, and solves the whole plan."),
    "d3": ("v3:d3", None, None, "One rule: twenty-eight days of stock for six pantry products. About eleven thousand euros more. And the live plan hasn't changed yet."),
    "d4": ("v3:d4", 1.76, None, "This is exactly what the model read, right next to the original page."),
    "d5": ("v3:d5", None, None, "The solver checked all thirteen weeks. Here's the stock, before and after."),
    "d6": ("v3:d6", None, None, "One click, and it's live."),
    "d7a": ("v3:d7", None, 8.15, "Now a harder one: forty-five days for products from Thailand. One supplier has no country in the data."),
    "d7b": ("v3:d7", 8.5, None, "Agnes doesn't guess. It asks."),
    "d8": ("v3:d8", None, None, "We answer once. Only then does it propose: two data fixes, and two stock rules."),
    "d9a": ("v3:d9", None, 1.95, "And a rule no warehouse can hold?"),
    "d9b": ("v3:d9", 2.25, None, "Agnes says no, and tells you why."),
    "r1": ("v3:r1", None, None, "On all seventeen test cases, across all five levels, Agnes scores ninety-nine point nine percent."),
    "e1": ("v3:e1", None, None, "Agnes. Say it once. It's in the plan."),
}

# The cut. card: typed text (voice optional, hold = seconds after typing). app: a span of the recording between two
# marks; anchor = (event kind, index) puts the sentence `pre` seconds before that event.
SEQ = [
    ("card", {"html": "Every purchase plan follows rules.", "voice": "i1",
              "sub": "Days of stock. A closed supplier. A warehouse at 40 %.", "sub_word": 1.9}),
    ("card", {"html": '<span class="orb"></span>Agnes learns them in plain words.', "voice": "i2",
              "sub": "Nothing goes live until the planner approves.", "sub_word": 2.4}),
    ("app", {"span": "home>sent", "voice": "d1"}),
    ("app", {"span": "sent>pdf_done", "voice": "d2"}),
    ("app", {"span": "pdf_done>proposal_seen", "voice": "d3"}),
    ("card", {"html": "Every step opens.", "hold": 1.0}),
    ("app", {"span": "proposal_seen>original", "voice": "d4"}),
    ("app", {"span": "original>chart", "voice": "d5"}),
    ("card", {"html": "Nothing goes live until the planner says so.", "hold": 1.1}),
    ("app", {"span": "chart>approved", "voice": "d6", "anchor": ("click", -1), "pre": 0.3}),
    ("app", {"span": "approved>gap_done", "voice": "d7a"}),
    ("card", {"html": "Agnes doesn't guess. It asks.", "voice": "d7b"}),
    ("app", {"span": "gap_done>answer_done", "voice": "d8"}),
    ("card", {"html": "And a rule no warehouse can hold?", "voice": "d9a"}),
    ("app", {"span": "answer_done>decline_done", "voice": "d9b", "anchor": ("no", 0), "pre": 0.15}),
    ("card", {"html": "99.9 % on all 17 test cases.", "voice": "r1",
              "sub": "Across all five levels. Rules stored as data. Same rules, same plan."}),
    ("card", {"html": '<span class="orb"></span>Agnes.<br>Say it once. It\'s in the plan.', "voice": "e1", "hold": 3.2,
              "sub": "Spherecast challenge · CSEE × OpenAI Hackathon Munich 2026"}),
]


def read_wav(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).astype(float)


def voice(pid: str) -> np.ndarray:
    src, a, b, _ = PIECES[pid]
    folder, name = src.split(":")
    x = read_wav(BUILD / "voice" / f"{name}.wav" if folder == "v4" else V3 / "voice" / f"{name}.wav")
    x = x[int((a or 0) * RATE): int(b * RATE) if b else len(x)].copy()
    n = int(0.02 * RATE)  # soft edges where a clip was cut
    x[:n] *= np.linspace(0, 1, n)[:, None]
    x[-n:] *= np.linspace(1, 0, n)[:, None]
    return x


def encode(args: list, out: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args, "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                    "-r", str(FPS), "-pix_fmt", "yuv420p", str(out)], check=True)


def app_clip(k: int, item: dict, marks: dict) -> dict:
    """A span of the recording, fitted to its sentence. Returns its length, the voice offset and its events."""
    a, b = (marks["marks"][m] for m in item["span"].split(">"))
    parts = cut.pieces(a, b, marks["waits"])
    active = sum(e - s for s, e, w in parts if not w)
    waiting = [e - s for s, e, w in parts if w]
    wmin = sum(min(w, WAIT_MIN) for w in waiting)
    vlen = len(voice(item["voice"])) / RATE
    span_events = [(t, kind) for t, kind in marks["events"] if a <= t < b]
    anchor = None
    if "anchor" in item:
        kind, idx = item["anchor"]
        anchor = [t for t, k_ in span_events if k_ == kind][idx]
    offset = LEAD
    for _ in range(8):  # the offset moves the length, the length moves the speeds, the speeds move the anchor
        target = max(offset + vlen + TAIL, active / MAX_ACTIVE + wmin)
        if active + wmin <= target:
            sa = 1.0
            rest = target - active
            sw = max(1.0, sum(waiting) / rest) if waiting else 1.0
        else:
            sa = active / (target - wmin)
            sw = sum(waiting) / wmin if waiting else 1.0
        speeds = [(s, e, sw if w else sa) for s, e, w in parts]
        if anchor is None:
            break
        new = max(0.15, sfx.remap(anchor, speeds) - item.get("pre", 0.3))
        if abs(new - offset) < 0.01:
            break
        offset = new
    target = round(max(offset + vlen + TAIL, active / MAX_ACTIVE + wmin) * FPS) / FPS  # whole frames, so sound stays in sync
    chains = [f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=(PTS-STARTPTS)/{sp:.4f}[p{j}]" for j, (s, e, sp) in enumerate(speeds)]
    graph = ";".join(chains) + ";" + "".join(f"[p{j}]" for j in range(len(speeds))) + f"concat=n={len(speeds)}:v=1:a=0[raw];"
    graph += f"[raw]fps={FPS},tpad=stop_mode=clone:stop_duration=30,trim=duration={target:.3f},setpts=PTS-STARTPTS,format=yuv420p[v]"
    out = BUILD / "clips" / f"{k:02d}-app-{item['voice']}.mp4"
    if not fresh(out, graph):
        encode(["-i", str(V3 / "app.mp4"), "-filter_complex", graph, "-map", "[v]", "-t", f"{target:.3f}"], out)
        stamp(out, graph)
    events = [(sfx.remap(t, speeds), kind) for t, kind in span_events]
    print(f"  {k:2d} app  {item['voice']:4} {target:5.1f}s  active {active:4.1f}s x{sa:.2f}, waiting {sum(waiting):4.1f}s x{sw:.2f}"
          + (f", voice at {offset:.2f}s" if anchor is not None else ""))
    return {"clip": out, "len": target, "voice_at": offset, "events": [e for e in events if e[0] is not None]}


def fresh(out: Path, key: str) -> bool:
    """True when out was made from exactly this recipe (so a re-run renders only what changed)."""
    mark = out.with_suffix(".stamp")
    return out.exists() and mark.exists() and mark.read_text() == hashlib.sha1(key.encode()).hexdigest()


def stamp(out: Path, key: str) -> None:
    out.with_suffix(".stamp").write_text(hashlib.sha1(key.encode()).hexdigest())


def frame_of(clip: Path, last: bool, out: Path) -> Path:
    pick = ["-sseof", "-0.5", "-i", str(clip), "-update", "1"] if last else ["-i", str(clip), "-frames:v", "1"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *pick, "-q:v", "2", str(out)], check=True)
    return out


async def render_cards(cards: list) -> None:
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        page = await browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        await page.goto((DEMO / "v4" / "card.html").as_uri())
        for c in cards:
            key = json.dumps({k: c[k] for k in ("html", "sub", "start", "speed", "length", "fadeIn", "fadeOut", "textOut", "subAt")})
            key += "".join(hashlib.sha1(Path(f).read_bytes()).hexdigest() for f in (c["prev_frame"], c["next_frame"]) if f)
            key += (DEMO / "v4" / "card.html").read_text()
            if fresh(c["clip"], key):
                continue
            folder = BUILD / "cards" / c["name"]
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            spec = {k: c[k] for k in ("html", "sub", "start", "speed", "length", "fadeIn", "fadeOut", "textOut", "subAt")}
            spec["under"] = "-"
            # the app frame it dissolves from, then the one it dissolves into
            for t_frame in range(round(c["length"] * FPS)):
                t = t_frame / FPS
                under = c["prev_frame"] if t < c["length"] / 2 else c["next_frame"]
                if under != spec["under"]:
                    spec["under"] = under
                    await page.evaluate("s => setCard(s)", spec)
                await page.evaluate("t => render(t)", t)
                await page.screenshot(path=str(folder / f"{t_frame:05d}.jpg"), type="jpeg", quality=95)
            encode(["-framerate", str(FPS), "-i", str(folder / "%05d.jpg"), "-vf", "scale=1920:1080:flags=lanczos"], c["clip"])
            stamp(c["clip"], key)
            print(f"     card {c['name']:4} {c['length']:5.1f}s rendered")
        await browser.close()


def card_plan(k: int, item: dict, prev_kind: str | None, next_kind: str | None) -> dict:
    """Timing of a card: letters, its voice and its length; the frames are rendered later."""
    start = TYPE_START if prev_kind == "app" else 0.25
    text = item["html"].replace("<br>", " ")
    while "<" in text:  # plain letters only, to time them
        i = text.index("<")
        text = text[:i] + text[text.index(">", i) + 1:]
    typed = start + sum(TYPE_SPEED * (0.6 if ch == " " else 1) for ch in text)
    keys = []
    t = start
    for ch in text:
        if ch.strip():
            keys.append(t)
        t += TYPE_SPEED * (0.6 if ch == " " else 1)
    vat = 0.3 if prev_kind == "app" else 0.15
    vlen = len(voice(item["voice"])) / RATE if item.get("voice") else 0
    length = typed + item.get("hold", 0.9)
    if item.get("voice"):
        length = max(length, vat + vlen + (TAIL if next_kind else 0.0))
    if next_kind == "app":
        length += FADE
    length = round(length * FPS) / FPS
    name = f"{k:02d}"
    return {"name": name, "html": item["html"], "sub": item.get("sub", ""), "start": start, "speed": TYPE_SPEED,
            "length": length, "fadeIn": FADE if prev_kind == "app" else 0, "fadeOut": FADE if next_kind == "app" else 0,
            "textOut": 0.3 if next_kind == "card" else 0,
            "subAt": vat + item["sub_word"] if "sub_word" in item else None,
            "voice_at": vat, "keys": keys, "clip": BUILD / "clips" / f"{k:02d}-card.mp4",
            "events": ([(0.0, "whoosh")] if prev_kind == "app" else []) + [(t, "type") for t in keys]}


def finish(joined: Path, out: Path, music: Path, volume: float = cut.MUSIC_VOLUME) -> None:
    """As demo/make.py finish(): the music bed quietly under everything, then -16 LUFS, here in two passes, so the
    loudness lands on the target (one pass of loudnorm ends about 1 LU short on a track with quiet card stretches)."""
    total = cut.length(joined)
    bed = (f"[1:a]atrim=duration={total:.3f},volume={volume},afade=t=in:d=1.5,afade=t=out:st={max(0, total - 3):.3f}:d=3[m];"
           f"[0:a][m]amix=inputs=2:normalize=0:duration=first")
    inputs = ["-i", str(joined), "-i", str(music)]
    target = "I=-16:TP=-1.5:LRA=11"
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *inputs, "-filter_complex", f"{bed},loudnorm={target}:print_format=json[a]",
                            "-map", "[a]", "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    m = json.loads(probe[probe.rindex("{"): probe.rindex("}") + 1])
    measured = (f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
                f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", f"{bed},loudnorm={target}:{measured},aresample={RATE}[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", str(RATE),
                    "-movflags", "+faststart", str(out)], check=True)


def write_wav(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


def main():
    marks = json.loads((V3 / "app.marks.json").read_text())
    for d in ("clips", "cards"):
        (BUILD / d).mkdir(parents=True, exist_ok=True)
    kinds = [kind for kind, _ in SEQ]
    built = []
    print("app beats")
    for k, (kind, item) in enumerate(SEQ):
        if kind == "app":
            built.append(app_clip(k, item, marks))
        else:
            built.append(card_plan(k, item, kinds[k - 1] if k else None, kinds[k + 1] if k + 1 < len(kinds) else None))
    print("cards")
    cards = []
    for k, (kind, item) in enumerate(SEQ):
        if kind != "card":
            continue
        c = built[k]
        c["prev_frame"] = str(frame_of(built[k - 1]["clip"], True, BUILD / "cards" / f"{k:02d}-prev.jpg")) if k and kinds[k - 1] == "app" else None
        c["next_frame"] = str(frame_of(built[k + 1]["clip"], False, BUILD / "cards" / f"{k:02d}-next.jpg")) if k + 1 < len(kinds) and kinds[k + 1] == "app" else None
        cards.append(c)
    asyncio.run(render_cards(cards))

    # One track: every sentence and every sound at its time in the whole video.
    for b in built:
        b.setdefault("len", b.get("length"))
    total = sum(b["len"] for b in built)
    speech = np.zeros((int((total + 1) * RATE), 2))
    events, cues, at = [], [], 0.0
    for (kind, item), b in zip(SEQ, built):
        if item.get("voice"):
            v = voice(item["voice"])
            i = int((at + b["voice_at"]) * RATE)
            speech[i: i + len(v)] += v
            cues.append((at + b["voice_at"], len(v) / RATE, PIECES[item["voice"]][3]))
        events += [(at + t, kind_) for t, kind_ in b["events"]]
        at += b["len"]
    sounds = BUILD / "sfx.wav"
    sfx.track(events, total, sounds)
    fx = read_wav(sounds)
    mix = speech[: len(fx)] + fx[: len(speech)]
    write_wav(BUILD / "speech+sfx.wav", mix[: int(total * RATE)])

    listing = BUILD / "clips.txt"
    listing.write_text("".join(f"file '{b['clip']}'\n" for b in built))
    joined = BUILD / "joined.mov"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(BUILD / "speech+sfx.wav"),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "pcm_s16le", "-t", f"{total:.3f}", str(joined)], check=True)
    OUT.mkdir(exist_ok=True)
    out = OUT / "v4-agnes-demo.mp4"
    finish(joined, out, DEMO / "build" / "music" / "pitch.wav")
    out.with_suffix(".srt").write_text(cut.subtitles(cues))
    (BUILD / "timeline.json").write_text(json.dumps(
        [{"kind": kind, "voice": item.get("voice"), "text": item.get("html"), "len": round(b["len"], 3)} for (kind, item), b in zip(SEQ, built)], indent=1))
    print(f"  -> {out.relative_to(DEMO.parent)}  {cut.length(out):.1f}s")


if __name__ == "__main__":
    main()

"""Cut video 6: the hook of video 5 (Bart, filmed by the team, 0:00-0:25, ending on the finger pressing send), then
the app demo of video 4 (same recording, same cards), the whole video in the narrator's voice of video 5 ("George").
Nothing new is recorded: the hook is demo/build/v5/hook.mp4, the app is demo/build/v3/app.mp4.

    python demo/v6/voice.py      # the narrator's lines of the demo part
    python demo/v6/make.py       # needs the v5 hook, the v3 recording and Playwright (for the cards)

Music as in video 5, version 2: Chopin under the hook until Agnes pops up, Fred again quietly from the demo on, its
drop on Agnes' first answer, fading out under the end card. Loudness -16 LUFS. Writes demo/out/v6-bart-demo.mp4 and .srt.
"""
import asyncio
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
import make as cut  # noqa: E402
import sfx  # noqa: E402

_spec = importlib.util.spec_from_file_location("make_v4", DEMO / "v4" / "make.py")  # video 4, for its app beats and cards
v4 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v4)

BUILD = DEMO / "build" / "v6"
V5 = DEMO / "build" / "v5"
OUT = DEMO / "out"
RAW = DEMO / "raw"
RATE, FPS = v4.RATE, v4.FPS
CHOPIN = RAW / "Chopin - Nocturne op.9 No.2.mp3"
FRED = RAW / "Fred Again, feat Blessed Madonna- Marea ( Weve lost Dancing) (Instrumental).mp3"
FRED_DROP = 47.75  # the beat comes back here in the song

TEXTS = {k: v for k, v in json.loads((DEMO / "v6" / "voice.json").read_text()).items() if k != "_"}
HOOK_TEXTS = {k: v.replace("[deadpan] ", "") for k, v in json.loads((DEMO / "v5" / "voice.json").read_text()).items()}

# Video 4's cut without its two intro cards (the hook tells that part now), with Bart instead of "we".
SEQ = [
    ("app", {"span": "home>sent", "voice": "d1"}),
    ("app", {"span": "sent>pdf_done", "voice": "d2"}),
    ("app", {"span": "pdf_done>proposal_seen", "voice": "d3"}),
    ("card", {"html": "Every step opens.", "hold": 1.0}),
    ("app", {"span": "proposal_seen>original", "voice": "d4"}),
    ("app", {"span": "original>chart", "voice": "d5"}),
    ("card", {"html": "Nothing goes live until Bart says so.", "hold": 1.1}),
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


def voice(pid: str) -> np.ndarray:
    x = v4.read_wav(BUILD / "voice" / f"{pid}.wav")
    n = int(0.02 * RATE)
    x[:n] *= np.linspace(0, 1, n)[:, None]
    x[-n:] *= np.linspace(1, 0, n)[:, None]
    return x


# video 4's helpers, pointed at this video's voice and folder
v4.voice = voice
v4.BUILD = BUILD
v4.PIECES = {k: (None, None, None, t) for k, t in TEXTS.items()}


def music(joined: Path, out: Path, agnes: float, demo: float, drop: float) -> None:
    total = cut.length(joined)
    chopin = f"0.8*(1-min(1,max(0,(t-{agnes - 0.2:.3f})/0.6)))"
    fred_from = FRED_DROP - (drop - demo)
    fred = f"(0.09*min(1,t/1.6))*(1-0.25*min(1,max(0,(t-{drop - demo + 1.2:.3f})/1.5)))"
    bed = (f"[1:a]atrim=duration={agnes + 1:.3f},volume='{chopin}':eval=frame,afade=t=in:d=1.0,apad[c];"
           f"[2:a]atrim=start={fred_from:.3f},asetpts=PTS-STARTPTS,atrim=duration={total - demo:.3f},"
           f"volume='{fred}':eval=frame,afade=t=out:st={max(0, total - demo - 3.5):.3f}:d=3.5,"
           f"adelay={int(demo * 1000)}:all=1,apad[f];"
           f"[0:a][c][f]amix=inputs=3:normalize=0:duration=first")
    inputs = ["-i", str(joined), "-i", str(CHOPIN), "-i", str(FRED)]
    target = "I=-16:TP=-1.5:LRA=11"
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *inputs, "-filter_complex", f"{bed},loudnorm={target}:print_format=json[a]",
                            "-map", "[a]", "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    m = json.loads(probe[probe.rindex("{"): probe.rindex("}") + 1])
    measured = (f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
                f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", f"{bed},loudnorm={target}:{measured},aresample={RATE}[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", str(RATE),
                    "-movflags", "+faststart", str(out)], check=True)


def main():
    marks = json.loads((v4.V3 / "app.marks.json").read_text())
    hook = json.loads((V5 / "hook.json").read_text())
    for d in ("clips", "cards"):
        (BUILD / d).mkdir(parents=True, exist_ok=True)

    # the hook, re-encoded like the other clips so they join without a glitch
    head = BUILD / "clips" / "hook.mp4"
    if not head.exists() or head.stat().st_mtime < (V5 / "hook.mp4").stat().st_mtime:
        v4.encode(["-i", str(V5 / "hook.mp4"), "-vf", "fps=30,format=yuv420p"], head)
    hook_len = round(cut.length(V5 / "hook.mp4") * FPS) / FPS

    kinds = ["hook"] + [kind for kind, _ in SEQ]
    built = []
    print("app beats")
    for k, (kind, item) in enumerate(SEQ):
        prev, nxt = kinds[k], kinds[k + 2] if k + 2 < len(kinds) else None
        if kind == "app":
            built.append(v4.app_clip(k + 1, item, marks))
        else:
            built.append(v4.card_plan(k + 1, item, "card" if prev == "hook" else prev, nxt))
    print("cards")
    cards = []
    for k, (kind, item) in enumerate(SEQ):
        if kind != "card":
            continue
        c = built[k]
        c["prev_frame"] = str(v4.frame_of(built[k - 1]["clip"], True, BUILD / "cards" / f"{k + 1:02d}-prev.jpg")) if k and SEQ[k - 1][0] == "app" else None
        c["next_frame"] = str(v4.frame_of(built[k + 1]["clip"], False, BUILD / "cards" / f"{k + 1:02d}-next.jpg")) if k + 1 < len(SEQ) and SEQ[k + 1][0] == "app" else None
        cards.append(c)
    asyncio.run(v4.render_cards(cards))

    for b in built:
        b.setdefault("len", b.get("length"))
    total = hook_len + sum(b["len"] for b in built)
    track = np.zeros((int((total + 1) * RATE), 2))
    h = v4.read_wav(V5 / "hook.mp4")[: int(hook_len * RATE)]
    track[: len(h)] += h
    manifest = json.loads((V5 / "voice" / "manifest.json").read_text())  # lengths of the hook's lines
    cues = [(t, manifest[sid]["dur"], HOOK_TEXTS[sid]) for sid, t in hook["say"].items()]
    events, at, drop = [], hook_len, None
    for (kind, item), b in zip(SEQ, built):
        if item.get("voice") == "d3":
            drop = at
        if item.get("voice"):
            v = voice(item["voice"])
            i = int((at + b["voice_at"]) * RATE)
            track[i: i + len(v)] += v
            cues.append((at + b["voice_at"], len(v) / RATE, TEXTS[item["voice"]]))
        events += [(at - hook_len + t, kind_) for t, kind_ in b["events"]]
        at += b["len"]
    sounds = BUILD / "sfx.wav"
    sfx.track(events, total - hook_len, sounds)
    fx = v4.read_wav(sounds)
    i = int(hook_len * RATE)
    n = min(len(fx), len(track) - i)
    track[i: i + n] += fx[:n]
    v4.write_wav(BUILD / "audio.wav", track[: int(total * RATE)])

    listing = BUILD / "clips.txt"
    listing.write_text(f"file '{head}'\n" + "".join(f"file '{b['clip']}'\n" for b in built))
    joined = BUILD / "joined.mov"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(BUILD / "audio.wav"),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "pcm_s16le", "-t", f"{total:.3f}", str(joined)], check=True)
    OUT.mkdir(exist_ok=True)
    out = OUT / "v6-bart-demo.mp4"
    music(joined, out, hook["agnes"], hook_len, drop)
    out.with_suffix(".srt").write_text(cut.subtitles(cues))
    (BUILD / "timeline.json").write_text(json.dumps(
        [{"kind": "hook", "len": hook_len}] + [{"kind": kind, "voice": item.get("voice"), "text": item.get("html"), "len": round(b["len"], 3)}
                                               for (kind, item), b in zip(SEQ, built)], indent=1))
    print(f"  drop at {drop:.1f}s  -> {out.relative_to(DEMO.parent)}  {cut.length(out):.1f}s")


if __name__ == "__main__":
    main()

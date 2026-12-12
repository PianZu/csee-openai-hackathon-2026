"""Langfuse video, version 5: version 4's picture with the team's own voice (demo/raw/Karlsplatz.m4a, one take of
voice4.json) instead of the AI narrator, and captions burned in like video 5 (demo/v5/captions.py).

    python demo/langfuse/make5.py     # needs the build of make4.py (demo/build/langfuse/v4) and ATLASCLOUD_API_KEY

The take is cut at its sentences (word times by speech recognition). Version 4 is cut at the same sentences; where a
sentence of the take is longer than its stretch of picture, the picture runs a little slower, otherwise the take gets
a pause. Sounds are placed again from the scenes' events. Writes demo/out/v4-langfuse-5.mp4 and .srt.
"""
import asyncio
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
DEMO = HERE.parent
sys.path.insert(0, str(DEMO))
import make as cut  # noqa: E402
import sfx  # noqa: E402


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V4 = DEMO / "build" / "langfuse" / "v4"
BUILD = DEMO / "build" / "langfuse" / "v5"
TAKE = DEMO / "raw" / "Karlsplatz.m4a"
OUT = DEMO / "out" / "v4-langfuse-5.mp4"
RATE, FPS, PRE = 48000, 30, 0.2
SCENES = ["intro", "trace", "exp", "fix", "outro"]
# on screen, numbers are figures
NUMBERS = [(r"\bJanuary twenty-fifth\b", "January 25"), (r"\bFebruary seventh\b", "February 7"),
           (r"\bseventeen\b", "17"), (r"\bthree in sixty\b", "3 in 60"), (r"\bpoint eight eight\b", "0.88"),
           (r"\bpoint nine nine\b", "0.99"), (r"\bweeks four and five\b", "weeks 4 and 5"),
           (r"\bexcept four and five\b", "except 4 and 5")]


def sentences() -> list[str]:
    """The lines of voice4.json, one per sentence, in order (as the subtitles of version 4)."""
    import re
    texts = json.loads((HERE / "voice4.json").read_text())
    return [s for k, v in texts.items() if k != "_" for s in re.split(r"(?<=[.!?])\s+", v) if s]


def take_words() -> list[dict]:
    path = BUILD / "take.words.json"
    if path.exists():
        return json.loads(path.read_text())
    v5voice = load("v5voice", DEMO / "v5" / "voice.py")
    from voice import env_key
    words = v5voice.words(BUILD / "take.wav", env_key("ATLASCLOUD_API_KEY"))
    path.write_text(json.dumps(words))
    return words


def read(path: Path, channels=2) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", str(channels), "-ar", str(RATE), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, channels).astype(float)


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    # the take, cleaned a little: rumble off, light noise reduction, even level
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(TAKE), "-af",
                    "highpass=f=80,afftdn=nf=-42,acompressor=threshold=-22dB:ratio=2.5:attack=8:release=120,loudnorm=I=-19:TP=-2",
                    "-ac", "1", "-ar", str(RATE), str(BUILD / "take.wav")], check=True)
    words = take_words()
    lines = sentences()

    # where each sentence starts in the take: its first word, found by spelling (the take's words may differ)
    starts, i = [], 0
    for line in lines:
        first = line.split()[0].strip(",.").lower()[:2]
        while i < len(words) and not (words[i]["w"].lower()[:2] == first and (i == 0 or words[i - 1]["w"][-1] in ".,:;!?")):
            i += 1
        starts.append(words[i]["s"])
        i += 1
    take_end = cut.length(BUILD / "take.wav")

    # where each sentence starts in version 4's picture (its subtitles) and the scene offsets
    srt = (DEMO / "out" / "v4-langfuse-4.srt").read_text().strip().split("\n\n")
    def secs(s):
        h, m, rest = s.split(":")
        return int(h) * 3600 + int(m) * 60 + float(rest.replace(",", "."))
    vstarts = [secs(block.split("\n")[1].split(" --> ")[0]) for block in srt]
    assert len(vstarts) == len(lines), (len(vstarts), len(lines))
    scenes = {s["id"]: s for s in json.loads((V4 / "scenes.json").read_text())}
    offsets, at = {}, 0.0
    for sid in SCENES:
        offsets[sid] = at
        at += cut.length(V4 / f"scene-{sid}.voiced.mp4")
    video_end = at

    # segments: sentence k runs from just before its start to just before the next one, in picture and in the take
    vcuts = [0.0] + [t - PRE for t in vstarts[1:]] + [video_end]
    tcuts = [starts[0] - vstarts[0]] + [t - PRE for t in starts[1:]] + [take_end]
    segs, at = [], 0.0
    for k in range(len(lines)):
        vl, tl = vcuts[k + 1] - vcuts[k], tcuts[k + 1] - tcuts[k]
        length = round(max(vl, tl) * FPS) / FPS
        segs.append({"v0": vcuts[k], "v1": vcuts[k + 1], "t0": tcuts[k], "t1": tcuts[k + 1], "at": at, "len": length})
        print(f"  {k:2d} picture {vl:5.2f}s take {tl:5.2f}s -> {length:5.2f}s  x{vl / length:.2f}  {lines[k][:48]}")
        at += length
    total = at

    def remap(t):  # a time of version 4 -> the new video
        for s in segs:
            if s["v0"] <= t < s["v1"] or s is segs[-1]:
                return s["at"] + (t - s["v0"]) * s["len"] / (s["v1"] - s["v0"])

    # picture
    chains = "".join(f"[0:v]trim={s['v0']:.3f}:{s['v1']:.3f},setpts=(PTS-STARTPTS)*{s['len'] / (s['v1'] - s['v0']):.5f},"
                     f"fps={FPS},tpad=stop_mode=clone:stop_duration=1,trim=duration={s['len']:.4f}[p{k}];" for k, s in enumerate(segs))
    graph = chains + "".join(f"[p{k}]" for k in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=0,format=yuv420p[v]"
    picture = BUILD / "picture.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(V4 / "joined.mp4"), "-filter_complex", graph, "-map", "[v]",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(FPS), str(picture)], check=True)

    # sound: the take's sentences at their places, the scenes' sounds moved with the picture
    take = read(BUILD / "take.wav", 1)[:, 0]
    track = np.zeros((int((total + 1) * RATE), 2))
    for s in segs:
        piece = take[int(max(0, s["t0"]) * RATE): int(s["t1"] * RATE)].copy()
        n = int(0.03 * RATE)
        piece[:n] *= np.linspace(0, 1, n)
        piece[-n:] *= np.linspace(1, 0, n)
        i = int((s["at"] + max(0, -s["t0"])) * RATE)
        track[i: i + len(piece)] += piece[:, None]
    events = [(remap(offsets[sid] + t - scenes[sid].get("skip", 0.0)), kind) for sid in SCENES for t, kind in scenes[sid]["events"]]
    sfx.track(events, total, BUILD / "sfx.wav")
    fx = read(BUILD / "sfx.wav")
    track[: len(fx)] += 0.8 * fx[: len(track)]
    import wave
    with wave.open(str(BUILD / "audio.wav"), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes((np.clip(track[: int(total * RATE)], -1, 1) * 32767).astype(np.int16).tobytes())

    # captions like video 5: the script's words on the take's word times
    caps = load("captions", DEMO / "v5" / "captions.py")
    caps.BUILD, caps.NUMBERS = BUILD, []  # figures go in before the line is cut into phrases
    import re
    cues, srt_cues, i = [], [], 0
    for k, line in enumerate(lines):
        s = segs[k]
        shown = line
        for pattern, figure in NUMBERS:
            shown = re.sub(pattern, figure, shown)
        script = shown.split()
        heard = [w for w in words if tcuts[k] + PRE - 0.05 <= w["s"] < (tcuts[k + 1] + PRE - 0.05 if k + 1 < len(lines) else 1e9)]
        t0, t1 = heard[0]["s"], heard[-1]["s"] + 0.35
        if len(heard) == len(script):
            times = [w["s"] for w in heard]
        else:  # spread the script's words over the spoken stretch by their length
            sizes = np.cumsum([0] + [len(x) + 1 for x in script])
            times = [t0 + (t1 - t0) * sizes[j] / sizes[-1] for j in range(len(script))]
        start = s["at"] + (t0 - s["t0"]) if s["t0"] >= 0 else s["at"] + t0 - s["t0"]
        rel = [{"w": x, "s": t - t0} for x, t in zip(script, times)]
        dur = t1 - t0
        cues += caps.phrases(rel, start, dur)
        srt_cues.append((start, dur, shown))
    cues.sort()
    cues = [(a, min(b, cues[j + 1][0]) if j + 1 < len(cues) else b, t) for j, (a, b, t) in enumerate(cues)]
    images = asyncio.run(caps.render([""] + [t for _, _, t in cues]))
    blank, listing, at = images[0], [], 0.0
    for (a, b, _), image in zip(cues, images[1:]):
        if a > at:
            listing.append((blank, a - at))
        listing.append((image, b - max(a, at)))
        at = b
    listing.append((blank, max(0.1, total - at)))
    (BUILD / "captions.txt").write_text("".join(f"file '{p}'\nduration {d:.3f}\n" for p, d in listing) + f"file '{blank}'\n")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(BUILD / "captions.txt"),
                    "-vf", "fps=30,format=rgba", "-c:v", "png", "-t", f"{total:.3f}", str(BUILD / "captions.mov")], check=True)
    print("\n".join(f"  {a:6.2f} {t}" for a, _, t in cues))

    joined = BUILD / "joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(picture), "-i", str(BUILD / "captions.mov"), "-i", str(BUILD / "audio.wav"),
                    "-filter_complex", "[1:v]fps=30,format=rgba[c];[0:v][c]overlay=0:H-h:format=auto,format=yuv420p[v]",
                    "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-c:a", "pcm_s16le",
                    "-t", f"{total:.3f}", str(joined)], check=True)
    cut.finish(joined, OUT, DEMO / "build" / "music" / "pitch.wav")
    OUT.with_suffix(".srt").write_text(cut.subtitles(srt_cues))
    print(f"  -> {OUT.relative_to(DEMO.parent)}  {cut.length(OUT):.1f}s")


if __name__ == "__main__":
    main()

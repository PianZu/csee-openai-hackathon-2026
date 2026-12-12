"""Cut the story video (second style): shorten the stretches where Agnes was working, lay the music and the sound
effects (clicks, keys, letters on the cards, new steps) under it.

    python demo/v2/make.py        # needs demo/build/v2/story.mp4 from demo/v2/record.py

The music comes from ElevenLabs (demo/build/music/story.wav, made by demo/sounds.py); without it, music() makes a
simple bed from code. Writes demo/out/v2-agnes-story.mp4.
"""
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

sys_path = str(Path(__file__).resolve().parents[1])
import sys  # noqa: E402
sys.path.insert(0, sys_path)
import sfx  # noqa: E402

DEMO = Path(__file__).resolve().parents[1]
BUILD = DEMO / "build" / "v2"
OUT = DEMO / "out"
WAIT = 4.2      # seconds a stretch of waiting for Agnes lasts in the cut
RATE = 48000


def pieces(marks: dict, waits: list, end: float):
    """(start, end, speed) pieces: waits play faster, everything else in real time."""
    out, t = [], 0.0
    for a, b in sorted(waits):
        a, b = max(a, t), max(b, t)
        if a > t:
            out.append((t, a, 1.0))
        if b - a > 0.05:
            out.append((a, b, max(1.0, (b - a) / WAIT)))
        t = b
    if end > t:
        out.append((t, end, 1.0))
    return out


def note(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def music(seconds: float, path: Path) -> None:
    rng = np.random.default_rng(7)
    n = int(seconds * RATE) + RATE
    left, right = np.zeros(n), np.zeros(n)
    beat = 60 / 80
    bar = 4 * beat
    # Fmaj7, Cmaj7/E, Am7, G6 (two bars each), in MIDI notes
    chords = [[53, 57, 60, 64], [52, 55, 59, 60], [57, 60, 64, 67], [55, 59, 62, 64]]
    roots = [41, 40, 45, 43]
    span = 2 * bar
    t_all = np.arange(n) / RATE

    def add(start, sig, pan=0.0):
        i = int(start * RATE)
        j = min(n, i + len(sig))
        if i >= n:
            return
        left[i:j] += sig[: j - i] * (1 - pan) * 0.5 ** 0.5 * 1.0
        right[i:j] += sig[: j - i] * (1 + pan) * 0.5 ** 0.5 * 1.0

    k = 0
    start = 0.0
    while start < seconds:
        chord, root = chords[k % 4], roots[k % 4]
        dur = span + 1.6
        t = np.arange(int(dur * RATE)) / RATE
        env = np.minimum(1, t / 1.3) * np.minimum(1, np.maximum(0, (dur - t) / 1.6))
        pad = np.zeros_like(t)
        for m in chord:
            for det in (-0.0018, 0.0018):
                f = note(m) * (1 + det)
                pad += np.sin(2 * np.pi * f * t) + 0.22 * np.sin(4 * np.pi * f * t) + 0.06 * np.sin(6 * np.pi * f * t)
        add(start, 0.020 * pad * env)
        # bass on each bar
        for b in range(2):
            tb = np.arange(int(bar * 1.1 * RATE)) / RATE
            eb = np.minimum(1, tb / 0.04) * np.exp(-tb * 0.9)
            add(start + b * bar, 0.09 * np.sin(2 * np.pi * note(root) * tb) * eb)
        # arpeggio after the first four bars: eighth notes over the chord, an octave up
        if start >= 2 * span - 0.01:
            order = [0, 2, 1, 3, 2, 1, 3, 2]
            for s in range(16):
                if rng.random() < 0.18:
                    continue
                m = chord[order[s % 8]] + 12
                tp = np.arange(int(1.8 * RATE)) / RATE
                f = note(m)
                ep = np.minimum(1, tp / 0.006) * np.exp(-tp * 3.2)
                sig = (np.sin(2 * np.pi * f * tp) + 0.28 * np.sin(4 * np.pi * f * tp) * np.exp(-tp * 4) + 0.08 * np.sin(6 * np.pi * f * tp) * np.exp(-tp * 7))
                add(start + s * beat / 2, 0.055 * (0.75 + 0.25 * rng.random()) * sig * ep, pan=0.35 if s % 2 else -0.35)
        start += span
        k += 1

    # a little room: convolve with a decaying noise tail
    ir_t = np.arange(int(2.4 * RATE)) / RATE
    ir = rng.standard_normal(len(ir_t)) * np.exp(-ir_t * 2.6)
    ir[0] = 0
    ir /= np.sqrt((ir ** 2).sum())
    size = 1 << int(np.ceil(np.log2(n + len(ir))))
    def room(x):
        y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[:n]
        return 0.72 * x + 0.32 * y
    left, right = room(left), room(right)
    fade = np.minimum(1, t_all / 2.5) * np.minimum(1, np.maximum(0, (seconds - t_all) / 3.5))
    left, right = left * fade, right * fade
    peak = max(np.abs(left).max(), np.abs(right).max())
    left, right = left / peak * 0.5, right / peak * 0.5
    data = (np.stack([left, right], 1)[: int(seconds * RATE)] * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data.tobytes())


def main():
    meta = json.loads((BUILD / "story.marks.json").read_text())
    end = meta["marks"]["end"] + 0.4
    parts = pieces(meta["marks"], meta["waits"], end)
    # One pass: every frame gets its time in the cut, then fps=30 keeps one frame per output slot.
    expr, off = [], 0.0
    for a, b, speed in parts:
        expr.append(f"gte(T,{a:.3f})*lt(T,{b:.3f})*({off:.4f}+(T-{a:.3f})/{speed:.4f})")
        off += (b - a) / speed
    length = sum((b - a) / s for a, b, s in parts)
    for a, b, s in parts:
        print(f"  {a:6.1f}-{b:6.1f}s  x{s:.2f}")
    print(f"  length {length:.1f}s")
    track = DEMO / "build" / "music" / "story.wav"
    if not track.exists():
        track = BUILD / "music.wav"
        music(length, track)
    sounds = BUILD / "sfx.wav"
    events = [(sfx.remap(t, parts), kind) for t, kind in meta.get("events", [])]
    print(f"  {sfx.track([e for e in events if e[0] is not None], length, sounds)} sound effects")
    OUT.mkdir(exist_ok=True)
    out = OUT / "v2-agnes-story.mp4"
    vf = f"select='lt(t,{end:.3f})',setpts='({'+'.join(expr)})/TB',fps=30,format=yuv420p"
    audio = (f"[1:a]atrim=duration={length:.3f},volume=0.8,afade=t=in:d=1.2,afade=t=out:st={length - 3.5:.3f}:d=3.5[m];"
             f"[m][2:a]amix=inputs=2:normalize=0:duration=first,loudnorm=I=-16:TP=-1.5:LRA=11[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(BUILD / "story.mp4"), "-i", str(track), "-i", str(sounds),
                    "-vf", vf, "-filter_complex", audio, "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "medium",
                    "-crf", "16", "-c:a", "aac", "-b:a", "192k", "-t", f"{length:.3f}", "-movflags", "+faststart", str(out)], check=True)
    print(f"  -> {out.relative_to(DEMO.parent)}")


if __name__ == "__main__":
    main()

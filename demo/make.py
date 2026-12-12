"""Cut the demo videos from the recordings and the voice clips.

    python demo/make.py                  # ElevenLabs v3 through Atlas Cloud (demo/build/voice/atlas)
    python demo/make.py --eleven         # ElevenLabs directly (demo/build/voice/eleven)
    python demo/make.py --openai         # OpenAI voice (demo/build/voice/openai)
    python demo/make.py --draft          # macOS placeholder voice

Every scene of demo/script.json becomes one clip exactly as long as its voice. A slide is held or trimmed.
A part of the app recording plays clicks and typing at normal speed and speeds up only the stretches where
Agnes was working (they show the live steps, so they read as a time-lapse). Output: demo/out/v1-agnes-pitch.mp4 and .srt.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import sfx

DEMO = Path(__file__).resolve().parent
BUILD, OUT = DEMO / "build", DEMO / "out"
LEAD, TAIL, END = 0.3, 0.55, 1.6  # silence before and after each voice clip; extra hold at the end of a video
MUSIC_VOLUME = 0.12  # the music bed under the voice


def length(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out)


def pieces(t0: float, t1: float, waits: list) -> list[tuple[float, float, bool]]:
    """Split [t0, t1] into (start, end, is_wait) pieces."""
    out, pos = [], t0
    for a, b in sorted(waits):
        a, b = max(a, t0), min(b, t1)
        if b <= a:
            continue
        if a > pos:
            out.append((pos, a, False))
        out.append((a, b, True))
        pos = b
    if pos < t1:
        out.append((pos, t1, False))
    return [p for p in out if p[1] - p[0] > 0.02] or [(t0, t1, False)]


def app_filter(t0: float, t1: float, waits: list, target: float) -> tuple[str, str, list]:
    parts = pieces(t0, t1, waits)
    active = sum(b - a for a, b, w in parts if not w)
    waiting = sum(b - a for a, b, w in parts if w)
    if active + waiting <= target:
        speed_a = speed_w = 1.0
    elif active <= 0.8 * target:
        speed_a, speed_w = 1.0, waiting / (target - active)
    else:
        speed_a = active / (0.8 * target if waiting else target)
        speed_w = waiting / (0.2 * target) if waiting else 1.0
    chains = [f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{speed_w if w else speed_a:.4f}[p{k}]"
              for k, (a, b, w) in enumerate(parts)]
    joined = "".join(f"[p{k}]" for k in range(len(parts)))
    graph = ";".join(chains) + f";{joined}concat=n={len(parts)}:v=1:a=0[raw]"
    note = f"active {active:.1f}s x{speed_a:.2f}, waiting {waiting:.1f}s x{speed_w:.2f}"
    return graph, note, [(a, b, speed_w if w else speed_a) for a, b, w in parts]


def scene_clip(video: str, k: int, scene: str, visual: str, voice: Path, marks: dict, last: bool) -> tuple[Path, float]:
    target = LEAD + length(voice) + TAIL + (END if last else 0)
    out = BUILD / "scenes" / f"{video}-{k:02d}-{scene}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    if visual.startswith("slide:"):
        source = BUILD / f"slide{visual.split(':')[1]}.mp4"
        graph, note = "[0:v]trim=start=0.25,setpts=PTS-STARTPTS[raw]", "slide"
        events = [(0.0, "whoosh")] if k else []
    else:
        a, b = visual.split(":")[1].split(">")
        source = BUILD / "app.mp4"
        graph, note, parts = app_filter(marks["marks"][a], marks["marks"][b], marks["waits"], target)
        # The logged clicks, keys and steps of this stretch, at their time in the cut
        events = [(sfx.remap(t, parts), kind) for t, kind in marks.get("events", []) if marks["marks"][a] <= t < marks["marks"][b]]
        events = [(t, kind) for t, kind in events if t is not None]
    sounds = out.with_suffix(".sfx.wav")
    sfx.track(events, target, sounds)
    fade = f",fade=t=out:st={target - 0.9:.3f}:d=0.9" if last else ""
    afade = f",afade=t=out:st={target - 0.9:.3f}:d=0.9" if last else ""
    graph += (f";[raw]fps=30,tpad=stop_mode=clone:stop_duration=60,trim=duration={target:.3f},setpts=PTS-STARTPTS,"
              f"format=yuv420p{fade}[v];[1:a]adelay={int(LEAD * 1000)}:all=1,apad,atrim=duration={target:.3f}[vo];"
              f"[vo][2:a]amix=inputs=2:normalize=0:duration=first{afade}[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(source), "-i", str(voice), "-i", str(sounds), "-filter_complex", graph,
                    "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", "30",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", f"{target:.3f}", str(out)], check=True)
    print(f"  {scene:<9} {target:5.1f}s  {visual:<26} {note}")
    return out, target


def finish(joined: Path, out: Path, music: Path, volume: float = MUSIC_VOLUME) -> None:
    """The music bed quietly under everything, then the loudness of other online videos (-16 LUFS)."""
    total = length(joined)
    inputs, graph = ["-i", str(joined)], "[0:a]anull"
    if music.exists():
        inputs += ["-i", str(music)]
        graph = (f"[1:a]atrim=duration={total:.3f},volume={volume},afade=t=in:d=1.5,afade=t=out:st={max(0, total - 3):.3f}:d=3[m];"
                 f"[0:a][m]amix=inputs=2:normalize=0:duration=first")
    graph += ",loudnorm=I=-16:TP=-1.5:LRA=11[a]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "0:v", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out)], check=True)


def srt_time(t: float) -> str:
    h, rest = divmod(t, 3600)
    m, s = divmod(rest, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def subtitles(entries: list[tuple[float, float, str]]) -> str:
    """One cue per sentence, timed by its share of the scene's characters."""
    cues = []
    for start, voice_len, text in entries:
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if s]
        total = sum(len(s) for s in sentences)
        t = start
        for s in sentences:
            d = voice_len * len(s) / total
            cues.append((t, t + d, s))
            t += d
    return "\n".join(f"{n}\n{srt_time(a)} --> {srt_time(b)}\n{s}\n" for n, (a, b, s) in enumerate(cues, 1))


def main():
    draft = "--draft" in sys.argv
    engine = "draft" if draft else "openai" if "--openai" in sys.argv else "eleven" if "--eleven" in sys.argv else "atlas"
    script = json.loads((DEMO / "script.json").read_text())
    marks = json.loads((BUILD / "app.marks.json").read_text())
    names = [a for a in sys.argv[1:] if not a.startswith("--")] or list(script["videos"])
    OUT.mkdir(exist_ok=True)
    for video in names:
        print(video)
        plan = script["videos"][video]
        clips, entries, at = [], [], 0.0
        for k, (scene, visual) in enumerate(plan):
            voice = BUILD / "voice" / engine / f"{scene}.wav"
            if not voice.exists():
                sys.exit(f"missing voice clip {voice}; run demo/voice.py --{engine}")
            clip, d = scene_clip(video, k, scene, visual, voice, marks, k == len(plan) - 1)
            clips.append(clip)
            entries.append((at + LEAD, length(voice), script["scenes"][scene]))
            at += d
        listing = BUILD / "scenes" / f"{video}.txt"
        listing.write_text("".join(f"file '{c.name}'\n" for c in clips))
        name = video + {"draft": "-draft-voice", "openai": "-openai-voice", "atlas": "", "eleven": ""}[engine]
        out = OUT / f"{name}.mp4"
        joined = BUILD / "scenes" / f"{video}.joined.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing.name,
                        "-c", "copy", str(joined)], cwd=listing.parent, check=True)
        finish(joined, out, DEMO / "build" / "music" / "pitch.wav")
        (OUT / f"{name}.srt").write_text(subtitles(entries))
        print(f"  -> {out.relative_to(DEMO.parent)}  {length(out):.1f}s")


if __name__ == "__main__":
    main()

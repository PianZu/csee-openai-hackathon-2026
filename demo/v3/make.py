"""Cut the hook pitch (video 3): slides with their voice (part A), the app demo fitted to its sentences, slides
(part C), sound effects where things happen, the ElevenLabs music bed under all of it, and subtitles.

    python demo/v3/make.py     # after demo/v3/voice.py, record_app.py and record.py

Writes demo/out/v3-agnes-hook-pitch.mp4 and .srt (always 16:9, 1920 x 1080).
"""
import json
import subprocess
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
import make as cut  # noqa: E402
import sfx  # noqa: E402

BUILD = DEMO / "build" / "v3"
VOICE = BUILD / "voice"
OUT = DEMO / "out"
DEMO_BEATS = [("d1", "home>sent"), ("d2", "sent>pdf_done"), ("d3", "pdf_done>proposal_seen"), ("d4", "proposal_seen>original"),
              ("d5", "original>chart"), ("d6", "chart>approved"), ("d7", "approved>gap_done"), ("d8", "gap_done>answer_done"),
              ("d9", "answer_done>decline_done")]
ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", "30", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def part_with_voice(name: str) -> tuple[Path, list]:
    """A slide recording with its sentences placed where the page started them, and a whoosh on each slide change."""
    said = json.loads((BUILD / f"{name}.said.json").read_text())
    video = BUILD / f"{name}.mp4"
    events = BUILD / f"{name}.events.json"
    sounds = BUILD / f"{name}.sfx.wav"
    sfx.track(json.loads(events.read_text()) if events.exists() else [], cut.length(video), sounds)
    inputs = ["-i", str(video), "-i", str(sounds)]
    for s in said:
        inputs += ["-i", str(VOICE / f"{s['id']}.wav")]
    mix = "".join(f"[{k + 2}:a]adelay={int(s['t'] * 1000)}:all=1[a{k}];" for k, s in enumerate(said))
    mix += "[1:a]" + "".join(f"[a{k}]" for k in range(len(said))) + f"amix=inputs={len(said) + 1}:normalize=0,apad[a]"
    out = BUILD / f"{name}.voiced.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", f"[0:v]fps=30,format=yuv420p[v];{mix}",
                    "-map", "[v]", "-map", "[a]", "-t", f"{cut.length(video):.3f}", *ENC, str(out)], check=True)
    return out, said


def main():
    texts = json.loads((DEMO / "v3" / "voice.json").read_text())
    manifest = json.loads((VOICE / "manifest.json").read_text())
    marks = json.loads((BUILD / "app.marks.json").read_text())
    cut.BUILD = BUILD  # the app scenes come from demo/build/v3/app.mp4
    clips, cues, at = [], [], 0.0

    a, said = part_with_voice("partA")
    clips.append(a)
    cues += [(at + s["t"], manifest[s["id"]]["dur"], texts[s["id"]]) for s in said]
    at += cut.length(a)
    for k, (sid, span) in enumerate(DEMO_BEATS):
        # Clicks and typing never run faster than 1.6x: a short sentence gets a little silence after it instead.
        t0, t1 = (marks["marks"][x] for x in span.split(">"))
        active = sum(e - s for s, e, w in cut.pieces(t0, t1, marks["waits"]) if not w)
        cut.TAIL = max(0.55, active / 1.6 - cut.LEAD - manifest[sid]["dur"])
        clip, d = cut.scene_clip("hook", k, sid, f"app:{span}", VOICE / f"{sid}.wav", marks, False)
        cut.TAIL = 0.55
        clips.append(clip)
        cues.append((at + cut.LEAD, manifest[sid]["dur"], texts[sid]))
        at += d
    c, said = part_with_voice("partC")
    clips.append(c)
    cues += [(at + s["t"], manifest[s["id"]]["dur"], texts[s["id"]]) for s in said]
    at += cut.length(c)

    listing = BUILD / "hook.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in clips))
    joined = BUILD / "hook.joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)], check=True)
    OUT.mkdir(exist_ok=True)
    out = OUT / "v3-agnes-hook-pitch.mp4"
    cut.finish(joined, out, DEMO / "build" / "music" / "pitch.wav")
    out.with_suffix(".srt").write_text(cut.subtitles(cues))
    print(f"  -> {out.relative_to(DEMO.parent)}  {cut.length(out):.1f}s")


if __name__ == "__main__":
    main()

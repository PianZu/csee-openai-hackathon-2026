"""Cut video 5, the story of Bart (about 2:45): the filmed hook (hook.py), the app demo fitted to the narrator's sentences,
how we built it and the result (story.html), Bart again, the end card. Chopin under the hook, quieter under the rest.

    python demo/v5/make.py     # after voice.py, hook.py, record_app.py (or the replay) and record.py

Writes demo/out/v5-bart.mp4 and .srt (16:9, 1920 x 1080).
"""
import json
import subprocess
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
import make as cut  # noqa: E402
import sfx  # noqa: E402

BUILD = DEMO / "build" / "v5"
VOICE = BUILD / "voice"
OUT = DEMO / "out"
DEMO_BEATS = [("d1", "home>sent"), ("d2", "sent>pdf_done"), ("d3", "pdf_done>proposal_seen"), ("d4", "proposal_seen>quote_done"),
              ("d5", "quote_done>approved"), ("d6", "approved>gap_done"), ("d7", "gap_done>answer_done"),
              ("d8", "answer_done>decline_done"), ("d9", "decline_done>habits_seen"), ("d10", "habits_seen>habit_done")]
MUSIC = DEMO / "raw" / "Chopin - Nocturne op.9 No.2.mp3"
ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", "30", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def part_with_voice(name: str, hold: float | None = None) -> tuple[Path, list]:
    """A slide recording with its sentences placed where the page started them, and a whoosh on each slide change."""
    said = json.loads((BUILD / f"{name}.said.json").read_text())
    video = BUILD / f"{name}.mp4"
    manifest = json.loads((VOICE / "manifest.json").read_text())
    length = min(cut.length(video), said[-1]["t"] + manifest[said[-1]["id"]]["dur"] + hold) if hold else cut.length(video)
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
                    "-map", "[v]", "-map", "[a]", "-t", f"{length:.3f}", *ENC, str(out)], check=True)
    return out, said


def bart_again(texts: dict, manifest: dict) -> tuple[Path, list]:
    """Bart, happy, lifting his laptop (IMG_1325): "This is Bart." ... "Bart is happy now." """
    b1, b2 = 0.35, 0.35 + manifest["b1"]["dur"] + 0.7
    length = b2 + manifest["b2"]["dur"] + 0.9
    out = BUILD / "bart.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.2", "-t", f"{length:.3f}", "-i", str(BUILD / "broll" / "IMG_1325.MOV"),
                    "-i", str(VOICE / "b1.wav"), "-i", str(VOICE / "b2.wav"), "-filter_complex",
                    f"[0:v]fps=30,scale=1920:1080:flags=lanczos,setsar=1,format=yuv420p[v];"
                    f"[1:a]adelay={int(b1 * 1000)}:all=1[x];[2:a]adelay={int(b2 * 1000)}:all=1[y];"
                    f"[0:a]volume=0.25[r];[r][x][y]amix=inputs=3:normalize=0,apad,atrim=0:{length:.3f}[a]",
                    "-map", "[v]", "-map", "[a]", "-t", f"{length:.3f}", *ENC, str(out)], check=True)
    return out, [(b1, manifest["b1"]["dur"], texts["b1"]), (b2, manifest["b2"]["dur"], texts["b2"])]


def music(joined: Path, out: Path, hook: dict) -> None:
    """Chopin: clearly under the hook, gone at the boom, back quietly when Agnes comes, then under everything."""
    total = cut.length(joined)
    boom, back = hook["boom"], hook["agnes"] + 1.5
    level = (f"if(lt(t,{boom:.3f}),0.8,if(lt(t,{back:.3f}),0,"
             f"0.8-0.62*min(1,(t-{back:.3f})/3)))")
    graph = (f"[1:a]atrim=duration={total:.3f},volume='{level}':eval=frame,afade=t=in:d=1.0,"
             f"afade=t=out:st={max(0, total - 3):.3f}:d=3[m];[0:a][m]amix=inputs=2:normalize=0:duration=first,"
             f"loudnorm=I=-16:TP=-1.5:LRA=11[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined), "-i", str(MUSIC), "-filter_complex", graph,
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-movflags", "+faststart", str(out)], check=True)


def main():
    texts = json.loads((DEMO / "v5" / "voice.json").read_text())
    manifest = json.loads((VOICE / "manifest.json").read_text())
    marks = json.loads((BUILD / "app.marks.json").read_text())
    hook = json.loads((BUILD / "hook.json").read_text())
    cut.BUILD = BUILD  # the app scenes come from demo/build/v5/app.mp4
    clips, cues, at = [], [], 0.0

    clips.append(BUILD / "hook.mp4")
    cues += [(t, manifest[sid]["dur"], texts[sid].replace("[deadpan] ", "")) for sid, t in hook["say"].items()]
    at += cut.length(BUILD / "hook.mp4")
    for k, (sid, span) in enumerate(DEMO_BEATS):
        # Clicks and typing never run faster than 1.6x: a short sentence gets a little silence after it instead.
        t0, t1 = (marks["marks"][x] for x in span.split(">"))
        active = sum(e - s for s, e, w in cut.pieces(t0, t1, marks["waits"]) if not w)
        cut.TAIL = max(0.55, active / 1.6 - cut.LEAD - manifest[sid]["dur"])
        clip, d = cut.scene_clip("v5", k, sid, f"app:{span}", VOICE / f"{sid}.wav", marks, False)
        cut.TAIL = 0.55
        clips.append(clip)
        cues.append((at + cut.LEAD, manifest[sid]["dur"], texts[sid]))
        at += d
    c, said = part_with_voice("partC")
    clips.append(c)
    cues += [(at + s["t"], manifest[s["id"]]["dur"], texts[s["id"]]) for s in said]
    at += cut.length(c)
    b, said_b = bart_again(texts, manifest)
    clips.append(b)
    cues += [(at + t, d, x.replace("[deadpan] ", "")) for t, d, x in said_b]
    at += cut.length(b)
    e, said = part_with_voice("partE", hold=3.0)
    clips.append(e)
    cues += [(at + s["t"], manifest[s["id"]]["dur"], texts[s["id"]]) for s in said]

    # the parts differ in encoder settings: concat by re-encoding
    listing = BUILD / "v5.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in clips))
    joined = BUILD / "v5.joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-vf", "fps=30,format=yuv420p", *ENC, str(joined)], check=True)
    OUT.mkdir(exist_ok=True)
    out = OUT / "v5-bart.mp4"
    music(joined, out, hook)
    out.with_suffix(".srt").write_text(cut.subtitles(cues))
    print(f"  -> {out.relative_to(DEMO.parent)}  {cut.length(out):.1f}s")


if __name__ == "__main__":
    main()

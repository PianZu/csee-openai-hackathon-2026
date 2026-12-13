"""Cut video 5, version 2 (the old cut, make.py -> v5-bart.mp4, stays as it is).

What changed against version 1:
  - the hook (0:00-0:25, ending on the finger pressing send) is version 1's hook.mp4, unchanged; only the music differs
  - the app is filmed sharp at a true 16:9 (record_app.py), with calm 1.15x push-ins and without the "is live" toast
  - how we built it is one line Agnes travels along (story2.html, record.py --v2); the 17/17 slide is gone
  - captions like Apple's accessibility captions (captions.py): short phrases, white on transparent black
  - music: Chopin under the hook until the angel choir, Fred again quietly from the demo on, its drop on Agnes' first
    answer; Shock The World at the end, where a picture of pure joy fades in slowly over happy Bart

    python demo/v5/hook.py && python demo/v5/record.py --v2 && PW_PYTHON=python .venv/bin/python demo/v5/make_v2.py
    (PW_PYTHON: a Python with playwright, for the captions)

Writes demo/out/v5-bart-v2-final.mp4 and .srt (16:9, 1920 x 1080).
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
import make as cut  # noqa: E402

_spec = importlib.util.spec_from_file_location("make_v5", DEMO / "v5" / "make.py")  # version 1, for its helpers
make_v5 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_v5)

BUILD, VOICE, OUT, RAW = make_v5.BUILD, make_v5.VOICE, make_v5.OUT, DEMO / "raw"
ENC = make_v5.ENC
DEMO_BEATS = make_v5.DEMO_BEATS
TAG, OUT_NAME = "v5b", "v5-bart-v2-final.mp4"  # make_v3.py changes these
CHOPIN = RAW / "Chopin - Nocturne op.9 No.2.mp3"
FRED = RAW / "Fred Again, feat Blessed Madonna- Marea ( Weve lost Dancing) (Instrumental).mp3"
FRED_DROP = 47.75    # the beat comes back here in the song
SHOCK = RAW / "Shock The World (Slowed-Melody Version).mp3"
JOY = RAW / "peak-writing.png"
PAPER = "0xf4f2ed"


# The close-up of the ending: IMG_1325 from 6.95 s on, when the camera is calm (Bart left, the laptop right, like the
# mirrored picture), at 0.6x speed, cropped to 1.6x so Bart's face is about the size of the face in the picture
CLOSE_FROM, CLOSE_TO, CLOSE_SPEED = 6.95, 8.375, 0.6
CLOSE_CROP = "crop=2400:1350:660:240"  # of the 3840 x 2160 phone video
# where the laptop's screen shines from in the close-up (1920 x 1080): it drifts left as Bart lowers his arms
LIGHT_X0, LIGHT_X1, LIGHT_Y = 1600, 1480, 380


def laptop_light() -> Path:
    """A warm light with soft rays, made once: a bright core, a wide falloff and 22 faint rays."""
    out = BUILD / "laptop_light.png"
    if not out.exists():
        r = "hypot(X-W/2,Y-H/2)"
        edge = f"pow(max(0,1-{r}/995),1.6)"  # nothing left at the sprite's edge, so no seam in the picture
        alpha = (f"255*{edge}*min(1,1.05*exp(-pow({r}/300,2))+0.45*exp(-{r}/650)"
                 f"+0.5*exp(-{r}/560)*pow(0.5+0.5*cos(22*atan2(Y-H/2,X-W/2)),10))")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black@0:s=2000x2000,format=rgba",
                        "-vf", f"geq=r=255:g=240:b=196:a='{alpha}'", "-frames:v", "1", str(out)], check=True)
    return out


def bart_happy(texts: dict, manifest: dict) -> tuple[Path, list, float]:
    """Bart lifting his laptop (IMG_1325): "This is Bart." ... "Bart is happy now." Then the camera goes close, light
    pours out of the laptop and pure joy (the picture, mirrored) fades in over him."""
    b1, b2 = 0.35, 0.35 + manifest["b1"]["dur"] + 0.7
    glow = b2 + manifest["b2"]["dur"] + 0.2
    length = glow + 3.6
    drift = (CLOSE_TO - CLOSE_FROM) / CLOSE_SPEED
    light_x = f"{LIGHT_X0}-{LIGHT_X0 - LIGHT_X1}*min(1,max(0,(t-{glow:.3f})/{drift:.3f}))-1000"
    out = BUILD / "bart2.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(BUILD / "broll" / "IMG_1325.MOV"),
                    "-loop", "1", "-t", f"{length:.3f}", "-i", str(JOY), "-loop", "1", "-t", f"{length:.3f}", "-i", str(laptop_light()),
                    "-i", str(VOICE / "b1.wav"), "-i", str(VOICE / "b2.wav"), "-filter_complex",
                    f"[0:v]split[w][c];"
                    f"[w]trim=start=1.2:end={1.2 + glow:.3f},setpts=PTS-STARTPTS,fps=30,scale=1920:1080:flags=lanczos,setsar=1[wide];"
                    f"[c]trim=start={CLOSE_FROM}:end={CLOSE_TO},setpts=(PTS-STARTPTS)/{CLOSE_SPEED},framerate=fps=30,"
                    f"{CLOSE_CROP},scale=1920:1080:flags=lanczos,setsar=1,tpad=stop_mode=clone:stop_duration=4[close];"
                    f"[wide][close]concat=n=2:v=1:a=0,trim=duration={length:.3f}[bart];"
                    f"[2:v]fps=30,format=rgba,fade=t=in:st={glow:.3f}:d=0.8:alpha=1[light];"
                    f"[bart][light]overlay=x='{light_x}':y={LIGHT_Y - 1000}:eval=frame:enable='gte(t,{glow:.3f})'[lit];"
                    f"[1:v]fps=30,hflip,scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080,setsar=1,"
                    f"format=yuva420p,colorchannelmixer=aa=0.9,fade=t=in:st={glow + 0.7:.3f}:d=2.4:alpha=1[joy];"
                    f"[lit][joy]overlay=format=auto,format=yuv420p,fade=t=out:st={length - 0.5:.3f}:d=0.5:color={PAPER}[v];"
                    f"[3:a]adelay={int(b1 * 1000)}:all=1[x];[4:a]adelay={int(b2 * 1000)}:all=1[y];"
                    f"[0:a]atrim=start=1.2,asetpts=PTS-STARTPTS,volume=0.25[r];[r][x][y]amix=inputs=3:normalize=0,apad,atrim=0:{length:.3f}[a]",
                    "-map", "[v]", "-map", "[a]", "-t", f"{length:.3f}", *ENC, str(out)], check=True)
    return out, [(b1, manifest["b1"]["dur"], texts["b1"]), (b2, manifest["b2"]["dur"], texts["b2"])], glow


def dip_out(clip: Path, seconds: float = 0.45) -> Path:
    """The last app scene fades to the slides' paper, so the slides come in softly."""
    out = clip.with_name(clip.stem + ".dip.mp4")
    d = cut.length(clip)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(clip), "-vf",
                    f"fade=t=out:st={d - seconds:.3f}:d={seconds}:color={PAPER}", *ENC, str(out)], check=True)
    return out


def music(joined: Path, out: Path, at: dict) -> None:
    """Three songs, one after the other, quietly under the narrator:
    Chopin under the hook until Agnes pops up; Fred again, quiet, from the demo on,
    placed so that its drop lands on Agnes' first answer; Fred fades out slowly before the cut to happy Bart; Shock The World
    starts on that cut, up while the joy fades in, then under the end card."""
    total = cut.length(joined)
    agnes, demo, drop, arch_end, bart, glow = (at[k] for k in ("agnes", "demo", "drop", "arch_end", "bart", "glow"))
    chopin = f"0.8*(1-min(1,max(0,(t-{agnes - 0.2:.3f})/0.6)))"  # through the boom, out when Agnes pops up
    fred_from = FRED_DROP - (drop - demo)
    # Fred again fades out slowly (4 s, gone at the cut to happy Bart); Shock The World starts on the cut, at its level
    xf_out, xf_len = arch_end - 4.0, 4.0
    x = lambda t0: f"min(1,max(0,(t-{t0:.3f})/{xf_len}))"  # noqa: E731
    fred = (f"(0.09*min(1,t/1.6))*(1-0.25*min(1,max(0,(t-{drop - demo + 1.2:.3f})/1.5)))"
            f"*cos(PI/2*{x(xf_out - demo)})")
    shock_at = bart
    up = glow - shock_at
    # quieter than Fred's drop, and it rises slowly from the cut: an ease-in over 3 s, barely there in the first half second
    rise = "pow(min(1,t/3.0),2)"
    shock = f"{rise}*(0.11+0.11*min(1,max(0,(t-{up:.3f})/2.2))-0.11*min(1,max(0,(t-{up + 3.6:.3f})/1.2)))"
    graph = (f"[1:a]atrim=duration={agnes + 1:.3f},volume='{chopin}':eval=frame,afade=t=in:d=1.0,apad[c];"
             f"[2:a]atrim=start={fred_from:.3f},asetpts=PTS-STARTPTS,atrim=duration={xf_out + xf_len - demo:.3f},"
             f"volume='{fred}':eval=frame,adelay={int(demo * 1000)}:all=1,apad[f];"
             f"[3:a]atrim=duration={total - shock_at:.3f},volume='{shock}':eval=frame,"
             f"afade=t=out:st={max(0, total - shock_at - 2.5):.3f}:d=2.5,adelay={int(shock_at * 1000)}:all=1,apad[s];"
             f"[0:a][c][f][s]amix=inputs=4:normalize=0:duration=first,loudnorm=I=-16:TP=-1.5:LRA=11[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined), "-i", str(CHOPIN), "-i", str(FRED), "-i", str(SHOCK),
                    "-filter_complex", graph, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-ar", "48000", "-movflags", "+faststart", str(out)], check=True)


def main():
    texts = json.loads((DEMO / "v5" / "voice.json").read_text())
    manifest = json.loads((VOICE / "manifest.json").read_text())
    marks = json.loads((BUILD / "app.marks.json").read_text())
    # no confirmation sounds (approved, question, declined): only clicks, keys and the camera's moves
    marks["events"] = [e for e in marks["events"] if e[1] not in ("chime", "reply", "no")]
    hook = json.loads((BUILD / "hook.json").read_text())  # the hook of version 1, unchanged
    cut.BUILD = BUILD
    clips, cues, lines, at = [], [], [], 0.0
    times = {"agnes": hook["agnes"]}

    clips.append(BUILD / "hook.mp4")
    cues += [(t, manifest[sid]["dur"], texts[sid].replace("[deadpan] ", "")) for sid, t in hook["say"].items()]
    lines += [(t, sid) for sid, t in hook["say"].items()]
    at += cut.length(BUILD / "hook.mp4")
    times["demo"] = at
    for k, (sid, span) in enumerate(DEMO_BEATS):
        # Clicks and typing never run faster than 1.6x: a short sentence gets a little silence after it instead.
        t0, t1 = (marks["marks"][x] for x in span.split(">"))
        active = sum(e - s for s, e, w in cut.pieces(t0, t1, marks["waits"]) if not w)
        cut.TAIL = max(0.55, active / 1.6 - cut.LEAD - manifest[sid]["dur"])
        clip, d = cut.scene_clip(TAG, k, sid, f"app:{span}", VOICE / f"{sid}.wav", marks, False)
        cut.TAIL = 0.55
        if sid == "d3":
            times["drop"] = at
        if sid == DEMO_BEATS[-1][0]:
            clip = dip_out(clip)
        clips.append(clip)
        cues.append((at + cut.LEAD, manifest[sid]["dur"], texts[sid]))
        lines.append((at + cut.LEAD, sid))
        at += d
    c, said = make_v5.part_with_voice("arch2")
    clips.append(c)
    cues += [(at + s["t"], manifest[s["id"]]["dur"], texts[s["id"]]) for s in said]
    lines += [(at + s["t"], s["id"]) for s in said]
    at += cut.length(c)
    times["arch_end"] = at
    times["bart"] = at
    b, said_b, glow = bart_happy(texts, manifest)
    clips.append(b)
    cues += [(at + t, d, x.replace("[deadpan] ", "")) for t, d, x in said_b]
    lines += [(at + t, sid) for (t, _, _), sid in zip(said_b, ("b1", "b2"))]
    times["glow"] = at + glow
    at += cut.length(b)
    e, said = make_v5.part_with_voice("end2", hold=3.0)
    clips.append(e)
    cues += [(at + s["t"], manifest[s["id"]]["dur"], texts[s["id"]]) for s in said]

    # captions (captions.py): every narrator line but the end card's, which the card already shows
    spec = BUILD / f"{TAG}.captions.json"
    spec.write_text(json.dumps({"length": at + cut.length(e), "lines": lines}))
    subprocess.run([os.environ.get("PW_PYTHON", "python3"), str(DEMO / "v5" / "captions.py"), str(spec)], check=True)

    listing = BUILD / f"{TAG}.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in clips))
    joined = BUILD / f"{TAG}.joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-i", str(BUILD / "captions.mov"), "-filter_complex",
                    "[0:v]fps=30,format=yuv420p[b];[1:v]fps=30,format=rgba[c];[b][c]overlay=0:H-h:format=auto,format=yuv420p[v]",
                    "-map", "[v]", "-map", "0:a", *ENC, str(joined)], check=True)
    OUT.mkdir(exist_ok=True)
    out = OUT / OUT_NAME
    music(joined, out, times)
    out.with_suffix(".srt").write_text(cut.subtitles(cues))
    print("  " + "  ".join(f"{k} {v:.1f}s" for k, v in times.items()))
    print(f"  -> {out.relative_to(DEMO.parent)}  {cut.length(out):.1f}s")


if __name__ == "__main__":
    main()

"""Cut the Langfuse video (video 4): each recorded scene with its voice line, the click and typing sounds it logged,
the music bed of the pitch quietly under everything, -16 LUFS, and subtitles.

    python demo/langfuse/voice.py && python demo/langfuse/record.py && python demo/langfuse/make.py

Writes demo/out/v4-langfuse.mp4 and .srt (16:9, 1920 x 1080, 30 fps).
"""
import json
import subprocess
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
import make as cut  # noqa: E402
import sfx  # noqa: E402

BUILD = DEMO / "build" / "langfuse"
VOICE = BUILD / "voice"
OUT = DEMO / "out"
LEAD = 0.25  # as in record.py
ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", "30", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def scene(entry: dict) -> Path:
    """One scene: its sounds and voice mixed to a wav, then the picture cut (or held) to exactly that length."""
    sid, target = entry["id"], entry["target"]
    video, sounds = BUILD / f"scene-{sid}.mp4", BUILD / f"scene-{sid}.sfx.wav"
    audio, out = BUILD / f"scene-{sid}.audio.wav", BUILD / f"scene-{sid}.voiced.mp4"
    skip = entry.get("skip", 0.0)
    sfx.track([[t - skip, kind] for t, kind in entry["events"]], target, sounds)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(sounds), "-i", str(VOICE / f"{sid}.fast.wav"),
                    "-filter_complex", f"[1:a]adelay={int(LEAD * 1000)}:all=1[v];[0:a]volume=0.8[f];"
                    f"[v][f]amix=inputs=2:normalize=0:duration=longest,apad=whole_dur={target:.3f}[a]",
                    "-map", "[a]", "-t", f"{target:.3f}", "-ar", "48000", "-ac", "2", str(audio)], check=True)
    # Picture and sound in separate filter chains: one graph with both never ended on some clips.
    frames = round(target * 30)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{skip:.3f}", "-i", str(video), "-i", str(audio),
                    "-vf", "fps=30,format=yuv420p,tpad=stop_mode=clone:stop_duration=3", "-frames:v", str(frames),
                    "-map", "0:v", "-map", "1:a", *ENC, "-t", f"{frames / 30:.3f}", str(out)], check=True)
    return out


# The context scene: the existing app recording of video 3 (read only). The planner attaches the purchasing policy
# PDF and sends it (2x), Agnes works (a 27x time-lapse), then the proposal with its cost comes in (real time).
APP = DEMO / "build" / "v3" / "app.mp4"
APP_MARKS = DEMO / "build" / "v3" / "app.marks.json"
APP_PARTS = [(3.0, 10.8, 2.0), (10.8, 46.0, 27.0), (49.0, None, 1.0)]  # (from, to, speed); the last part fills up
FONT = "/System/Library/Fonts/SFNS.ttf"
CAPTION = "Rules in plain words  →  a checked purchase plan"


def app_scene(target: float) -> Path:
    parts, at = [], 0.0
    for a, b, speed in APP_PARTS:
        b = b if b is not None else a + (target - at) * speed + 0.1
        parts.append((a, b, speed, at))
        at += (b - a) / speed
    chains = "".join(f"[0:v]trim={a:.3f}:{b:.3f},setpts=(PTS-STARTPTS)/{speed}[p{k}];" for k, (a, b, speed, _) in enumerate(parts))
    caption = (f"drawtext=fontfile={FONT}:text='{CAPTION}':fontsize=44:fontcolor=0x141416:box=1:boxcolor=white@0.94:"
               f"boxborderw=22:x=(w-text_w)/2:y=h-text_h-44:alpha='min(1,max(0,(t-0.4)/0.4))'")
    graph = chains + "".join(f"[p{k}]" for k in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=0,fps=30,format=yuv420p,{caption}[v]"
    events = []
    for t, kind in json.loads(APP_MARKS.read_text())["events"]:
        for a, b, speed, start in parts:
            if a <= t < b and speed <= 2 and kind in ("click", "key", "pop", "reply"):
                events.append([start + (t - a) / speed, kind])
    events.append([parts[1][3], "whoosh"])
    video = BUILD / "scene-c1.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(APP), "-filter_complex", graph, "-map", "[v]",
                    "-frames:v", str(round(target * 30)), "-c:v", "libx264", "-preset", "medium", "-crf", "16", str(video)], check=True)
    return video, events


def main():
    scenes = json.loads((BUILD / "scenes.json").read_text())
    voice_c = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    str(VOICE / "c1.fast.wav")], capture_output=True, text=True).stdout)
    target_c = round(LEAD + voice_c + 0.3, 3)
    _, events_c = app_scene(target_c)
    scenes = [{"id": "c1", "events": events_c, "target": target_c, "skip": 0.0}] + scenes
    texts = json.loads((DEMO / "langfuse" / "voice.json").read_text())
    clips, cues, at = [], [], 0.0
    for entry in scenes:
        clip = scene(entry)
        clips.append(clip)
        voice = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                      str(VOICE / f"{entry['id']}.fast.wav")], capture_output=True, text=True).stdout)
        cues.append((at + LEAD, voice, texts[entry["id"]]))
        at += cut.length(clip)
    listing = BUILD / "joined.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in clips))
    joined = BUILD / "joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)],
                   check=True)
    OUT.mkdir(exist_ok=True)
    out = OUT / "v4-langfuse.mp4"
    cut.finish(joined, out, DEMO / "build" / "music" / "pitch.wav")
    out.with_suffix(".srt").write_text(cut.subtitles(cues))
    print(f"  -> {out.relative_to(DEMO.parent)}  {cut.length(out):.1f}s")


if __name__ == "__main__":
    main()

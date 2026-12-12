"""Cut the second version of the Langfuse video: the same parts as make.py (app clip, scenes, voice, sounds, music, -16 LUFS,
subtitles), from demo/build/langfuse/v2/ and voice2.json.

    python demo/langfuse/voice.py 2 && python demo/langfuse/record2.py && python demo/langfuse/make2.py

Writes demo/out/v4-langfuse-2.mp4 and .srt (16:9, 1920 x 1080, 30 fps); v4-langfuse.mp4 stays as it is.
"""
import importlib.util
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("lfmake", HERE / "make.py")
lf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lf)

V2 = lf.BUILD / "v2"
lf.BUILD, lf.VOICE = V2, V2 / "voice"  # scene() and app_scene() read these module globals at call time
OUT = lf.OUT / "v4-langfuse-2.mp4"


def seconds(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                capture_output=True, text=True).stdout)


def main():
    scenes = json.loads((V2 / "scenes.json").read_text())
    target_c = round(lf.LEAD + seconds(lf.VOICE / "c1.fast.wav") + 0.3, 3)
    _, events_c = lf.app_scene(target_c)
    scenes = [{"id": "c1", "events": events_c, "target": target_c, "skip": 0.0}] + scenes
    texts = json.loads((HERE / "voice2.json").read_text())
    clips, cues, at = [], [], 0.0
    for entry in scenes:
        clip = lf.scene(entry)
        clips.append(clip)
        cues.append((at + lf.LEAD, seconds(lf.VOICE / f"{entry['id']}.fast.wav"), texts[entry["id"]]))
        at += lf.cut.length(clip)
    listing = V2 / "joined.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in clips))
    joined = V2 / "joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)],
                   check=True)
    OUT.parent.mkdir(exist_ok=True)
    lf.cut.finish(joined, OUT, lf.DEMO / "build" / "music" / "pitch.wav")
    OUT.with_suffix(".srt").write_text(lf.cut.subtitles(cues))
    print(f"  -> {OUT.relative_to(lf.DEMO.parent)}  {lf.cut.length(OUT):.1f}s")


if __name__ == "__main__":
    main()

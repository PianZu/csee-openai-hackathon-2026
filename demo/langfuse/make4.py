"""Cut the Langfuse video, version 4: the scenes of record4.py with their voice and sounds, the music bed, -16 LUFS, subtitles.

    python demo/langfuse/voice.py 4 && python demo/langfuse/record4.py && python demo/langfuse/make4.py

Writes demo/out/v4-langfuse-4.mp4 and .srt (16:9, 1920 x 1080, 30 fps); the earlier versions stay as they are.
"""
import importlib.util
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lf = load("lfmake", "make.py")
V4 = lf.BUILD / "v4"
lf.BUILD, lf.VOICE = V4, V4 / "voice"  # scene() reads these module globals at call time
OUT = lf.OUT / "v4-langfuse-4.mp4"
R4 = load("lfrecord4", "record4.py")
SCENES = dict(R4.SCENES)


def seconds(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                capture_output=True, text=True).stdout)


def main():
    scenes = json.loads((V4 / "scenes.json").read_text())
    texts = json.loads((HERE / "voice4.json").read_text())
    clips, cues, at = [], [], 0.0
    for entry in scenes:
        clip = lf.scene(entry)
        clips.append(clip)
        parts, offset = SCENES[entry["id"]], 0.0
        for k, part in enumerate(parts):  # one cue per sentence, where record4.py placed it (with its pause after)
            length = seconds(lf.VOICE / f"{part}.clean.wav")
            cues.append((at + lf.LEAD + offset, length, texts[part]))
            offset += length + (R4.GAP + R4.AFTER.get(part, 0.0) if k < len(parts) - 1 else 0.0)
        at += lf.cut.length(clip)
    listing = V4 / "joined.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in clips))
    joined = V4 / "joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)],
                   check=True)
    OUT.parent.mkdir(exist_ok=True)
    lf.cut.finish(joined, OUT, lf.DEMO / "build" / "music" / "pitch.wav")
    OUT.with_suffix(".srt").write_text(lf.cut.subtitles(cues))
    print(f"  -> {OUT.relative_to(lf.DEMO.parent)}  {lf.cut.length(OUT):.1f}s")


if __name__ == "__main__":
    main()

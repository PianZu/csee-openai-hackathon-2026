"""Sound and narrator for the opening (demo/build/v5/overload.mp4): clicks and keys from demo/sfx.py, an error sound for every window
that pops up before the burst, the boom when everything comes at once, the whoosh when Agnes takes it in.

    python demo/v5/opening_sound.py              (after record_overload.py)
    python demo/v5/opening_sound.py --no-voice   (only the sounds: demo/out/v5-opening-no-voice.mp4)

Writes demo/build/v5/overload.sound.wav and demo/out/v5-opening-preview.mp4. The two sounds are in demo/v5/sfx.
"""
import json
import subprocess
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
import make  # noqa: E402
import sfx  # noqa: E402

BUILD = DEMO / "build" / "v5"
SFX = DEMO / "v5" / "sfx"


def main(voice: bool = True):
    events = json.loads((BUILD / "overload.events.json").read_text())
    seconds = make.length(BUILD / "overload.mp4")
    boom = next(t for t, kind in events if kind == "whoosh")
    agnes = [t for t, kind in events if kind == "whoosh"][1]
    errors = [t for t, kind in events if kind == "pop" and not boom - 0.05 < t < boom + 0.3 and t < agnes]
    say = json.loads((BUILD / "overload.say.json").read_text())
    rest = [[t, kind] for t, kind in events if kind in ("click", "key") or (kind == "whoosh" and t > boom)]
    sfx.track(rest, seconds, BUILD / "overload.sfx.wav")
    inputs = ["-i", str(BUILD / "overload.sfx.wav")]
    chains, labels = [], ["[0:a]"]
    for n, t in enumerate(errors):
        inputs += ["-i", str(SFX / "error.wav")]
        chains.append(f"[{n + 1}:a]volume=0.4,adelay={int(t * 1000)}:all=1[e{n}]")
        labels.append(f"[e{n}]")
    inputs += ["-i", str(SFX / "boom.wav")]
    chains.append(f"[{len(errors) + 1}:a]volume=1.0,adelay={int(boom * 1000)}:all=1[b]")
    labels.append("[b]")
    for n, (sid, t) in enumerate(say.items() if voice else []):
        inputs += ["-i", str(BUILD / "voice" / f"{sid}.wav")]
        chains.append(f"[{len(errors) + 2 + n}:a]volume=1.0,adelay={int(t * 1000)}:all=1[v{n}]")
        labels.append(f"[v{n}]")
    chains.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0,alimiter=limit=0.95,atrim=0:{seconds:.3f}[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(chains), "-map", "[a]",
                    str(BUILD / "overload.sound.wav")], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(BUILD / "overload.mp4"), "-i", str(BUILD / "overload.sound.wav"),
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                    str(DEMO / "out" / ("v5-opening-preview.mp4" if voice else "v5-opening-no-voice.mp4"))], check=True)
    print(f"  {len(errors)} error sounds, boom at {boom:.2f}s")


if __name__ == "__main__":
    main(voice="--no-voice" not in sys.argv)

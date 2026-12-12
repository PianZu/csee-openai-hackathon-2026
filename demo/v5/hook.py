"""The hook of video 5: the team's filmed sketch (demo/raw/Mein Film.mp4), recut, with the narrator and the sounds.

    python demo/v5/hook.py

Writes demo/build/v5/hook.mp4 (picture, narrator, sound effects; the music is added by make.py) and hook.json (when
the boom and Agnes happen, for the music). The shots, from the film and from the phone clips in demo/build/v5/broll:

  1  Bart at his desk, waves                    film 0.00-3.00     "This is Bart." ... awkward silence
  2  over his shoulder: he corrects the plan    film 3.00-6.46     "Bart is a supply planner. His software ..."
  3  the screen fills up, 1.5x faster           IMG_1322 13.4-24.21 one line per document as it pops up, then the boom
     everything at once                         IMG_1322 24.21-25.0
  4  Bart, hands in his hair                    film 8.80-12.39    "Bart changes one order in four by hand."
  5  Agnes takes it all in                      film 12.39-17.35   "This is Agnes. Bart says a rule once ..."
  6  his finger on the keys                     film 17.35-19.20   (the demo starts with what he typed)

The pop-ups in IMG_1322 are the opening page playing (overload.html), 1.43 s later than in overload.events.json.

    python demo/v5/hook.py --v2

Video 5, version 2: the hook ends on Agnes and the app's start screen (the narrator's last line runs on over it), and
the finger becomes its own clip, finger.mp4, which make_v2.py puts in the demo between typing the message and sending it.
Writes hook2.mp4, hook2.json and finger.mp4.
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
import sfx  # noqa: E402

BUILD = DEMO / "build" / "v5"
FILM = DEMO / "raw" / "Mein Film.mp4"
SCREEN = BUILD / "broll" / "IMG_1322.MOV"
SOUNDS = DEMO / "v5" / "sfx"
VOICE = BUILD / "voice"
OFFSET = 1.43        # IMG_1322 time = overload time + OFFSET
FAST = 1.5           # the screen filling up plays this much faster
SCREEN_IN, SCREEN_BURST, SCREEN_OUT = 13.4, 24.21, 25.0
# (source, start, end, speed)
SHOTS = [(FILM, 0.0, 3.0, 1.0), (FILM, 3.0, 6.46, 1.0), (SCREEN, SCREEN_IN, SCREEN_BURST, FAST),
         (SCREEN, SCREEN_BURST, SCREEN_OUT, 1.0), (FILM, 8.8, 12.39, 1.0), (FILM, 12.39, 17.35, 1.0), (FILM, 17.35, 19.2, 1.0)]


def finger() -> None:
    """Shot 6 alone, with its keys and the click on send: the demo cuts to it once the message is typed."""
    a, b = 17.35, 17.35 + 1.5  # ends with the finger on the key: no lifting it again
    keys = [[t, "key"] for t in np.arange(0.15, 1.2, 0.2)] + [[1.38, "click"]]
    sfx.track(keys, b - a, BUILD / "finger.sfx.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a}", "-t", f"{b - a:.3f}", "-i", str(FILM),
                    "-i", str(BUILD / "finger.sfx.wav"), "-filter_complex",
                    "[0:v]setpts=PTS-STARTPTS,fps=30,scale=1920:1080:flags=lanczos,setsar=1,format=yuv420p[v];"
                    f"[1:a]apad,atrim=0:{b - a:.3f}[a]", "-map", "[v]", "-map", "[a]", "-t", f"{b - a:.3f}",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", "30",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(BUILD / "finger.mp4")], check=True)
    print(f"  finger: {b - a:.2f}s, click at 1.38s")


def main(v2=False):
    global SHOTS, SCREEN_IN
    if v2:
        # shot 2 ends before the mail pops up on his screen (film 5.75); the screen starts that much earlier, so the
        # pop-ups stay where they were
        SCREEN_IN = SCREEN_IN - (6.46 - 5.72) * FAST
        # then as in version 1 up to the end of shot 5; "Agnes keeps it in every plan" runs on over the app's first
        # second (the start screen, before the demo moves), so nothing has to be slowed down
        SHOTS = [SHOTS[0], (FILM, 3.0, 5.72, 1.0), (SCREEN, SCREEN_IN, SCREEN_BURST, FAST), SHOTS[3], SHOTS[4],
                 SHOTS[5], (BUILD / "app.mp4", 0.0, 1.2, 1.0)]
        finger()
    starts, at = [], 0.0
    for src, a, b, speed in SHOTS:
        starts.append(at)
        at += (b - a) / speed
    end = at
    screen_at = lambda t: starts[2] + (t + OFFSET - SCREEN_IN) / FAST  # noqa: E731  overload time -> hook time
    events = json.loads((BUILD / "overload.events.json").read_text())
    burst = next(t for t, kind in events if kind == "whoosh")
    pops = [screen_at(t) for t, kind in events if kind == "pop" and t < burst - 0.05]
    boom = starts[3]
    agnes = starts[5] + 0.16
    manifest = json.loads((VOICE / "manifest.json").read_text())

    # the narrator: the documents are named as they pop up (mail, PDF, notes, list)
    say = {"o1": 0.4, "o2": starts[1] + 0.15, "o3": starts[1] + 1.85,
           "n1": pops[0], "n2": max(pops[1], pops[0] + manifest["n1"]["dur"] + 0.15), "n3": pops[2], "n4": pops[3],
           "o8": starts[4] + 0.95, "o10": agnes + 0.8, "o11": agnes + 2.3}
    if v2:
        say["o11"] = agnes + 2.1
        assert say["o11"] + manifest["o11"]["dur"] <= end, "the last line runs past the hook"
    for a, b in zip(say, list(say)[1:]):
        assert say[a] + manifest[a]["dur"] <= say[b] + 0.05, f"{a} runs into {b}"

    # sound effects: keys while he corrects the plan and at the end, an error for every pop-up, the boom, Agnes
    keys = [[t, "key"] for t in np.arange(starts[1] + 0.3, starts[1] + 1.3, 0.16)] + \
           [[t, "key"] for t in np.arange(starts[1] + 2.2, starts[1] + 2.9, 0.15)] + \
           ([] if v2 else [[t, "key"] for t in np.arange(starts[6] + 0.15, starts[6] + 1.2, 0.2)] + [[starts[6] + 1.45, "click"]])
    name = "hook2" if v2 else "hook"
    sfx.track(keys + [[agnes, "whoosh"]], end, BUILD / f"{name}.sfx.wav")
    inputs = ["-i", str(BUILD / f"{name}.sfx.wav")]
    chains, labels = [], ["[0:a]"]

    def add(path, t, volume, extra=""):
        n = len(inputs) // 2
        inputs.extend(["-i", str(path)])
        chains.append(f"[{n}:a]volume={volume}{extra},adelay={int(t * 1000)}:all=1[s{n}]")
        labels.append(f"[s{n}]")

    for t in pops:
        add(SOUNDS / "error.wav", t, 0.4)
    add(SOUNDS / "boom.wav", boom, 1.0)
    add(SOUNDS / "choir.wav", agnes, 0.32, ",afade=t=out:st=3.2:d=1.3")
    for sid, t in say.items():
        add(VOICE / f"{sid}.wav", t, 1.0)
    chains.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0,alimiter=limit=0.95,apad,atrim=0:{end:.3f}[a]")

    video_in, video = [], []
    for k, (src, a, b, speed) in enumerate(SHOTS):
        video_in += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(src)]
        video.append(f"[{len(inputs) // 2 + k}:v]setpts=(PTS-STARTPTS)/{speed},fps=30,scale=1920:1080:flags=lanczos,setsar=1,format=yuv420p[v{k}]")
    video.append("".join(f"[v{k}]" for k in range(len(SHOTS))) + f"concat=n={len(SHOTS)}:v=1:a=0[v]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, *video_in, "-filter_complex", ";".join(chains + video),
                    "-map", "[v]", "-map", "[a]", "-t", f"{end:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                    "-r", "30", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(BUILD / f"{name}.mp4")], check=True)
    (BUILD / f"{name}.json").write_text(json.dumps({"boom": boom, "agnes": agnes, "end": end, "say": say}, indent=1))
    print(f"  {name}: {end:.1f}s, {len(pops)} pop-ups, boom at {boom:.2f}s, Agnes at {agnes:.2f}s")


if __name__ == "__main__":
    main("--v2" in sys.argv)

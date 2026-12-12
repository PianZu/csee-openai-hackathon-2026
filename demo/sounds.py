"""Music and sound effects for the demo videos from ElevenLabs (Music v2.5 and SFX v3, through Atlas Cloud).

    python demo/sounds.py       # needs ATLASCLOUD_API_KEY in the environment or the repo's .env

Writes demo/build/music/<name>.wav and demo/build/sfx/<name>.wav. A sound is made again only when its prompt
changes. Without these files the cut falls back to the sounds made from code in demo/sfx.py.
"""
import hashlib
import json
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEMO = Path(__file__).resolve().parent
sys.path.insert(0, str(DEMO))
from voice import ATLAS, ATLAS_HEADERS, env_key  # noqa: E402

MUSIC = {
    # under the typed cards of the story video: carries it alone, no voice
    "story": (150, "Instrumental music for a calm, premium software product film. A warm felt piano motif over soft airy "
                   "synth pads and gentle plucked arpeggios. Light organic percussion and a soft kick enter after about "
                   "twenty seconds and build slowly. Hopeful, clean, modern, focused, around 92 BPM. Minimal and elegant, "
                   "never busy. A quiet resolved ending. No vocals."),
    # under the narrator of the pitches: leaves room for the voice
    "pitch": (190, "Instrumental underscore for a startup pitch with a narrator speaking over it. Minimal and modern: a "
                   "soft pulsing synth, warm muted piano chords, a light kick, a soft shaker and gentle sub bass, steady "
                   "around 100 BPM. Uplifting but understated, no lead melody, lots of space in the mid frequencies for the "
                   "voice. A slow build in the middle, a calm clean ending. No vocals."),
}
SFX = {
    "click": "A single soft mouse click on a modern trackpad, crisp and close, very short, no room, no echo",
    "key": "A single soft key press on a quiet modern laptop keyboard, one keystroke only, very short, close and dry",
    "pop": "A tiny soft UI pop, like a small bubble appearing in an app, very short, subtle, clean",
    "whoosh": "A soft airy swoosh transition for a presentation slide, gentle and smooth, short, no impact at the end",
    "reply": "A gentle two-note notification chime of a modern messaging app, soft, warm, short",
    "chime": "A bright, positive success chime of a modern app when a task is done, three rising notes, short and clean",
    "no": "A soft low error tone of a modern app, two descending notes, gentle not harsh, short",
    "type": "A single very soft typewriter key tick, tiny and subtle, very short",
}


def job(key: str, body: dict, out: Path, trim: bool) -> None:
    headers = {**ATLAS_HEADERS, "Authorization": f"Bearer {key}"}

    def call(url, data=None):
        request = urllib.request.Request(url, data=json.dumps(data).encode() if data else None, headers=headers)
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)

    run = call(f"{ATLAS}/generateAudio", body)
    for _ in range(400):
        if run["data"]["status"] in ("completed", "failed"):
            break
        time.sleep(2)
        run = call(f"{ATLAS}/prediction/{run['data']['id']}")
    if run["data"]["status"] != "completed":
        raise RuntimeError(f"{out.name}: {run['data'].get('error') or run['data']['status']}")
    raw = out.with_suffix(".download")
    request = urllib.request.Request(run["data"]["outputs"][0], headers=ATLAS_HEADERS)
    with urllib.request.urlopen(request, timeout=300) as response:
        raw.write_bytes(response.read())
    # Sound effects: cut the silence before and after, so the sound starts exactly at its event.
    cut = "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-55dB,areverse," if trim else ""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af", f"{cut}aresample=48000", "-ac", "2", str(out)], check=True)
    raw.unlink()


def main():
    key = env_key("ATLASCLOUD_API_KEY")
    if not key:
        sys.exit("No ATLASCLOUD_API_KEY in the environment or in .env.")
    work = []
    for name, (seconds, prompt) in MUSIC.items():
        body = {"model": "elevenlabs/music-v2.5/text-to-music", "prompt": prompt, "duration": seconds, "force_instrumental": True}
        work.append((DEMO / "build" / "music" / f"{name}.wav", body, False))
    for name, prompt in SFX.items():
        body = {"model": "elevenlabs/sfx-v3/text-to-sound-effects", "prompt": prompt, "duration": 1, "prompt_influence": 0.6,
                "output_format": "wav"}
        work.append((DEMO / "build" / "sfx" / f"{name}.wav", body, True))

    def one(item):
        out, body, trim = item
        out.parent.mkdir(parents=True, exist_ok=True)
        stamp = out.with_suffix(".stamp")
        sign = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
        if out.exists() and stamp.exists() and stamp.read_text() == sign:
            return
        job(key, body, out, trim)
        stamp.write_text(sign)
        print(f"  {out.relative_to(DEMO.parent)}", flush=True)

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(one, work))
    print("sounds ready")


if __name__ == "__main__":
    main()

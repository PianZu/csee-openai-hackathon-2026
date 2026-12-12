"""Voice for the Langfuse video (video 4): ElevenLabs v3 through Atlas Cloud, the Liam voice of video 3.

    python demo/langfuse/voice.py [2]  # needs ATLASCLOUD_API_KEY in the environment or the repo's .env

Reads demo/langfuse/voice.json and writes demo/build/langfuse/voice/<id>.wav and manifest.json (length per line).
With 2: voice2.json into demo/build/langfuse/v2/voice/ (the second cut of the story).
Unchanged lines are not made again.
"""
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from make import length  # noqa: E402
from voice import atlas_tts, env_key  # noqa: E402

VOICE = "TX3LPaxmHKxFdv7VOQHJ"  # "Liam", as in demo/v3/voice.py
STABILITY = 0.5
STORY = sys.argv[1] if len(sys.argv) > 1 else ""
FOLDER = DEMO / "build" / "langfuse" / (f"v{STORY}" if STORY else "") / "voice"


def main():
    key = env_key("ATLASCLOUD_API_KEY")
    if not key:
        sys.exit("No ATLASCLOUD_API_KEY in the environment or in .env.")
    FOLDER.mkdir(parents=True, exist_ok=True)
    texts = {k: v for k, v in json.loads((DEMO / "langfuse" / f"voice{STORY}.json").read_text()).items() if k != "_"}
    mfile = FOLDER / "manifest.json"
    manifest = json.loads(mfile.read_text()) if mfile.exists() else {}

    def one(item):
        sid, text = item
        stamp = hashlib.sha1(f"{VOICE}|{STABILITY}|{text}".encode()).hexdigest()[:12]
        out = FOLDER / f"{sid}.wav"
        if manifest.get(sid, {}).get("hash") == stamp and out.exists():
            return sid, manifest[sid]
        atlas_tts(text, key, out, voice=VOICE, stability=STABILITY)
        out.with_suffix(".raw.mp3").unlink(missing_ok=True)
        entry = {"hash": stamp, "dur": round(length(out), 3)}
        print(f"  {sid:4} {entry['dur']:5.1f}s  {text[:60]}")
        return sid, entry

    with ThreadPoolExecutor(4) as pool:
        for sid, entry in pool.map(one, texts.items()):
            manifest[sid] = entry
    manifest = {k: manifest[k] for k in texts}
    mfile.write_text(json.dumps(manifest, indent=1))
    print(f"voice ready: {sum(m['dur'] for m in manifest.values()):.1f}s spoken")


if __name__ == "__main__":
    main()

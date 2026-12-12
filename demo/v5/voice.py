"""Voice for video 5 (3-minute demo): ElevenLabs v3 through Atlas Cloud, plus the time of every word.

    python demo/v5/voice.py      # needs ATLASCLOUD_API_KEY in the environment or the repo's .env

Reads demo/v5/voice.json and writes demo/build/v5/voice/<id>.wav and manifest.json (length and word times per entry,
so slides can show a line exactly when its word is spoken). Unchanged texts are not made again.
"""
import base64
import hashlib
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from voice import ATLAS, ATLAS_HEADERS, atlas_tts, env_key  # noqa: E402
from make import length  # noqa: E402

VOICE = "TX3LPaxmHKxFdv7VOQHJ"  # "Liam": young, clear, American
NARRATOR = "JBFqnCBsd6RMkjVDRZzb"  # "George": dry British narrator, the voice of the whole video
STABILITY = 0.5
FOLDER = DEMO / "build" / "v5" / "voice"


def words(path: Path, key: str) -> list:
    """Word times by speech recognition (xAI STT through Atlas Cloud)."""
    mp3 = path.with_suffix(".stt.mp3")
    import subprocess
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-b:a", "96k", str(mp3)], check=True)
    audio = "data:audio/mpeg;base64," + base64.b64encode(mp3.read_bytes()).decode()
    mp3.unlink()
    headers = {**ATLAS_HEADERS, "Authorization": f"Bearer {key}"}

    def call(url, body=None):
        request = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers=headers)
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)

    job = call(f"{ATLAS}/generateAudio", {"model": "xai/stt-v1", "audio": audio, "language": "en"})
    for _ in range(80):
        if job["data"]["status"] in ("completed", "failed"):
            break
        time.sleep(1.5)
        job = call(f"{ATLAS}/prediction/{job['data']['id']}")
    result = job["data"].get("stt_result") or {}
    return [{"w": w["text"], "s": round(w["start"], 2)} for w in result.get("words", [])]


def main():
    key = env_key("ATLASCLOUD_API_KEY")
    if not key:
        sys.exit("No ATLASCLOUD_API_KEY in the environment or in .env.")
    FOLDER.mkdir(parents=True, exist_ok=True)
    texts = {k: v for k, v in json.loads((DEMO / "v5" / "voice.json").read_text()).items() if k != "_"}
    mfile = FOLDER / "manifest.json"
    manifest = json.loads(mfile.read_text()) if mfile.exists() else {}

    def one(item):
        sid, text = item
        voice = NARRATOR  # one narrator tells the whole story
        stamp = hashlib.sha1(f"{voice}|{STABILITY}|{text}".encode()).hexdigest()[:12]
        out = FOLDER / f"{sid}.wav"
        if manifest.get(sid, {}).get("hash") == stamp and out.exists() and manifest[sid].get("words"):
            return sid, manifest[sid]
        if manifest.get(sid, {}).get("hash") != stamp or not out.exists():
            atlas_tts(text, key, out, voice=voice, stability=STABILITY)
            out.with_suffix(".raw.mp3").unlink(missing_ok=True)
        entry = {"hash": stamp, "dur": round(length(out), 3), "words": words(out, key)}
        print(f"  {sid:4} {entry['dur']:5.1f}s  {len(entry['words'])} words")
        return sid, entry

    with ThreadPoolExecutor(4) as pool:
        for sid, entry in pool.map(one, texts.items()):
            manifest[sid] = entry
    mfile.write_text(json.dumps(manifest, indent=1))
    print(f"voice ready: {sum(m['dur'] for m in manifest.values()):.0f}s spoken")


if __name__ == "__main__":
    main()

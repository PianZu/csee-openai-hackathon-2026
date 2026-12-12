"""Voice for video 6: every line of demo/v6/voice.json in the narrator's voice of video 5 (ElevenLabs v3 "George"
through Atlas Cloud).

    python demo/v6/voice.py      # needs ATLASCLOUD_API_KEY in the environment or the repo's .env

Writes demo/build/v6/voice/<id>.wav; a clip is made again only when its text changes.
"""
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from voice import atlas_tts, env_key  # noqa: E402

VOICE, STABILITY = "JBFqnCBsd6RMkjVDRZzb", 0.5  # "George", the same as demo/v5/voice.py
FOLDER = DEMO / "build" / "v6" / "voice"


def main():
    key = env_key("ATLASCLOUD_API_KEY")
    if not key:
        sys.exit("No ATLASCLOUD_API_KEY in the environment or in .env.")
    FOLDER.mkdir(parents=True, exist_ok=True)
    texts = {k: v for k, v in json.loads((DEMO / "v6" / "voice.json").read_text()).items() if k != "_"}

    def one(item):
        sid, text = item
        stamp = hashlib.sha1(f"{VOICE}|{STABILITY}|{text}".encode()).hexdigest()[:12]
        out, mark = FOLDER / f"{sid}.wav", FOLDER / f"{sid}.stamp"
        if out.exists() and mark.exists() and mark.read_text() == stamp:
            return
        atlas_tts(text, key, out, voice=VOICE, stability=STABILITY)
        out.with_suffix(".raw.mp3").unlink(missing_ok=True)
        mark.write_text(stamp)
        print(f"  {sid}: {out.relative_to(DEMO.parent)}")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, texts.items()))
    print("voice ready")


if __name__ == "__main__":
    main()

"""Voice for the main demo (video 4): the new sentences of demo/v4/voice.json in the v3 voice (ElevenLabs v3 "Liam"
through Atlas Cloud). The demo sentences themselves are reused from demo/build/v3/voice.

    python demo/v4/voice.py      # needs ATLASCLOUD_API_KEY in the environment or the repo's .env

Writes demo/build/v4/voice/<id>.wav; a clip is made again only when its text changes.
"""
import hashlib
import json
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from voice import atlas_tts, env_key  # noqa: E402

VOICE, STABILITY = "TX3LPaxmHKxFdv7VOQHJ", 0.5  # the same as demo/v3/voice.py
FOLDER = DEMO / "build" / "v4" / "voice"


def main():
    key = env_key("ATLASCLOUD_API_KEY")
    if not key:
        sys.exit("No ATLASCLOUD_API_KEY in the environment or in .env.")
    FOLDER.mkdir(parents=True, exist_ok=True)
    texts = {k: v for k, v in json.loads((DEMO / "v4" / "voice.json").read_text()).items() if k != "_"}
    for sid, text in texts.items():
        stamp = hashlib.sha1(f"{VOICE}|{STABILITY}|{text}".encode()).hexdigest()[:12]
        out, mark = FOLDER / f"{sid}.wav", FOLDER / f"{sid}.stamp"
        if out.exists() and mark.exists() and mark.read_text() == stamp:
            continue
        atlas_tts(text, key, out, voice=VOICE, stability=STABILITY)
        out.with_suffix(".raw.mp3").unlink(missing_ok=True)
        mark.write_text(stamp)
        print(f"  {sid}: {out.relative_to(DEMO.parent)}")
    print("voice ready")


if __name__ == "__main__":
    main()

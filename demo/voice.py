"""Voice clips for the demo videos: one clip per scene of demo/script.json.

The clips come from ElevenLabs v3 through Atlas Cloud (ATLASCLOUD_API_KEY, from the environment or the repo's .env).
--draft makes placeholder clips with the macOS voice "Daniel", only to time the cut.

    python demo/voice.py            # ElevenLabs v3 through Atlas Cloud
    python demo/voice.py --eleven   # ElevenLabs directly (ELEVENLABS_API_KEY)
    python demo/voice.py --openai   # OpenAI text to speech (OPENAI_API_KEY), when no ElevenLabs key works
    python demo/voice.py --draft    # macOS say, for timing

Clips land in demo/build/voice/<engine>/<scene>.wav; a clip is made again only when its text or voice changes.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DEMO = Path(__file__).resolve().parent
ROOT = DEMO.parent
VOICE_ID = os.environ.get("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")  # "George": calm, warm narrator
MODEL = os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2")


def env_key(name: str = "ELEVENLABS_API_KEY") -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip().removeprefix("export ").strip() == name:
                return value.strip().strip('"').strip("'") or None
    return None


OPENAI_TTS = os.environ.get("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
OPENAI_VOICE = os.environ.get("OPENAI_TTS_VOICE", "ash")
TEMPO = 1.08  # a little brisker than the model's pace, pitch unchanged
STYLE = ("A calm, confident product narrator for a startup pitch video. Warm and clear, unhurried, "
         "with natural pauses between sentences. Not salesy.")


def openai_tts(text: str, key: str, out: Path) -> None:
    body = json.dumps({"model": OPENAI_TTS, "voice": OPENAI_VOICE, "input": text, "instructions": STYLE,
                       "response_format": "wav"}).encode()
    request = urllib.request.Request("https://api.openai.com/v1/audio/speech", data=body,
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    raw = out.with_suffix(".raw.wav")
    with urllib.request.urlopen(request, timeout=120) as response:
        raw.write_bytes(response.read())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af", f"atempo={TEMPO}", "-ar", "48000", "-ac", "2", str(out)], check=True)


ATLAS = "https://api.atlascloud.ai/api/v1/model"
ATLAS_HEADERS = {"Content-Type": "application/json", "User-Agent": "demo-voice/1.0"}


def atlas_tts(text: str, key: str, out: Path, voice: str = VOICE_ID, stability: float = 0.5) -> None:
    """ElevenLabs v3 through Atlas Cloud: start a job, wait for it, fetch the mp3."""
    headers = {**ATLAS_HEADERS, "Authorization": f"Bearer {key}"}

    def call(url, body=None):
        request = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers=headers)
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)

    job = call(f"{ATLAS}/generateAudio", {"model": "elevenlabs/v3/text-to-speech", "text": text, "voice": voice,
                                         "stability": stability, "language_code": "en", "apply_text_normalization": "on"})
    for _ in range(120):
        if job["data"]["status"] in ("completed", "failed"):
            break
        time.sleep(1.5)
        job = call(f"{ATLAS}/prediction/{job['data']['id']}")
    if job["data"]["status"] != "completed":
        raise RuntimeError(f"Atlas Cloud: {job['data'].get('error') or job['data']['status']}")
    raw = out.with_suffix(".raw.mp3")
    request = urllib.request.Request(job["data"]["outputs"][0], headers=ATLAS_HEADERS)
    with urllib.request.urlopen(request, timeout=120) as response:
        raw.write_bytes(response.read())
    trim = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af", f"{trim},areverse,{trim},areverse",
                    "-ar", "48000", "-ac", "2", str(out)], check=True)


def to_wav(src: Path, dst: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ar", "48000", "-ac", "2", str(dst)], check=True)


def eleven(text: str, before: str, after: str, key: str, out: Path) -> None:
    body = json.dumps({
        "text": text, "model_id": MODEL, "previous_text": before, "next_text": after,
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.8, "style": 0.15, "use_speaker_boost": True},
    }).encode()
    request = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}?output_format=mp3_44100_128",
        data=body, headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"})
    mp3 = out.with_suffix(".mp3")
    with urllib.request.urlopen(request, timeout=120) as response:
        mp3.write_bytes(response.read())
    to_wav(mp3, out)


def say(text: str, out: Path) -> None:
    aiff = out.with_suffix(".aiff")
    subprocess.run(["say", "-v", "Daniel", "-r", "172", "-o", str(aiff), text], check=True)
    to_wav(aiff, out)


def main() -> None:
    draft, use_openai = "--draft" in sys.argv, "--openai" in sys.argv
    use_atlas = not draft and not use_openai and "--eleven" not in sys.argv
    key = None if draft else env_key("OPENAI_API_KEY" if use_openai else "ATLASCLOUD_API_KEY" if use_atlas else "ELEVENLABS_API_KEY")
    if not draft and not key:
        sys.exit("No API key in the environment or in .env. Use --draft for placeholder voices.")
    engine = "draft" if draft else "openai" if use_openai else "atlas" if use_atlas else "eleven"
    folder = DEMO / "build" / "voice" / engine
    folder.mkdir(parents=True, exist_ok=True)
    scenes = json.loads((DEMO / "script.json").read_text())["scenes"]
    ids = list(scenes)
    for n, scene in enumerate(ids):
        text = scenes[scene]
        voice = f"{OPENAI_TTS}|{OPENAI_VOICE}|{STYLE}|{TEMPO}" if use_openai else f"{VOICE_ID}|{MODEL}"
        stamp = hashlib.sha1(f"{engine}|{voice}|{text}".encode()).hexdigest()[:12]
        out, mark = folder / f"{scene}.wav", folder / f"{scene}.stamp"
        if out.exists() and mark.exists() and mark.read_text() == stamp:
            continue
        if draft:
            say(text, out)
        elif use_openai:
            openai_tts(text, key, out)
        elif use_atlas:
            atlas_tts(text, key, out)
        else:
            before = scenes[ids[n - 1]] if n else ""
            after = scenes[ids[n + 1]] if n + 1 < len(ids) else ""
            eleven(text, before, after, key, out)
        mark.write_text(stamp)
        print(f"{scene}: {out.relative_to(ROOT)}")
    print(f"voice clips ready ({engine})")


if __name__ == "__main__":
    main()

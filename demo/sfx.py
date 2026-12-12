"""Sound effects for the demo videos, made from code (no samples, no licence, the same every time).

    python demo/sfx.py          # writes the single sounds to demo/sfx/*.wav, to listen or to use elsewhere

The cut scripts call track() with the events a recording logged (clicks, keys, steps, answers, slides) and mix the
result quietly under the voice or the music.
"""
import wave
from pathlib import Path

import numpy as np

RATE = 48000
FOLDER = Path(__file__).resolve().parent / "sfx"


def _t(seconds: float) -> np.ndarray:
    return np.arange(int(seconds * RATE)) / RATE


def _band(x: np.ndarray, low: float, high: float) -> np.ndarray:
    """Band-pass by masking the spectrum with soft edges."""
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    mask = 1 / (1 + (low / np.maximum(f, 1)) ** 4) / (1 + (f / high) ** 4)
    return np.fft.irfft(spec * mask, len(x))


def _norm(x: np.ndarray, peak: float = 0.9) -> np.ndarray:
    return x / (np.abs(x).max() + 1e-9) * peak


def _fade(x: np.ndarray, attack: float = 0.002) -> np.ndarray:
    n = max(1, int(attack * RATE))
    x = x.copy()
    x[:n] *= np.linspace(0, 1, n)
    x[-n:] *= np.linspace(1, 0, n)
    return x


def sounds() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(11)
    out = {}
    # click: a short bright tick with a little body, like a trackpad click
    t = _t(0.045)
    tick = _band(rng.standard_normal(len(t)), 1800, 7000) * np.exp(-t * 260)
    body = np.sin(2 * np.pi * 1150 * t) * np.exp(-t * 140) * 0.5
    out["click"] = _fade(_norm(tick + body))
    # keys: soft, low keyboard thocks in four slightly different variants
    for k in range(4):
        t = _t(0.05)
        noise = _band(rng.standard_normal(len(t)), 350 + 60 * k, 3200 + 300 * k) * np.exp(-t * (160 + 20 * k))
        thock = np.sin(2 * np.pi * (170 + 25 * k) * t) * np.exp(-t * 90) * 0.6
        out[f"key{k}"] = _fade(_norm(noise + thock))
    # pop: a small rising bubble for a new step
    t = _t(0.09)
    f = 520 + 900 * (t / t[-1]) ** 0.6
    out["pop"] = _fade(_norm(np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-t * 40) * np.minimum(1, t / 0.004)))
    # whoosh: air that swells and fades, for a slide or a camera move
    t = _t(0.55)
    env = np.sin(np.pi * t / t[-1]) ** 2
    air = np.zeros(len(t))
    noise = rng.standard_normal(len(t))
    for i, c in enumerate(np.linspace(500, 2400, 6)):  # a band that sweeps upward
        part = _band(noise, c * 0.7, c * 1.4)
        w = np.exp(-((t / t[-1] - i / 5) ** 2) / 0.05)
        air += part * w
    out["whoosh"] = _fade(_norm(air * env), 0.01)
    # reply: two soft notes, an answer arrived
    def bell(freq, dur, decay):
        t = _t(dur)
        return (np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * freq * 2.01 * t) + 0.08 * np.sin(2 * np.pi * freq * 3.02 * t)) \
            * np.exp(-t * decay) * np.minimum(1, t / 0.006)
    reply = np.zeros(int(0.7 * RATE))
    a, b = bell(880, 0.5, 9), bell(1318.5, 0.55, 8)
    reply[: len(a)] += a
    reply[int(0.11 * RATE): int(0.11 * RATE) + len(b)] += b
    out["reply"] = _fade(_norm(reply), 0.01)
    # chime: approved and live, a bright major arpeggio
    chime = np.zeros(int(1.6 * RATE))
    for i, freq in enumerate((1046.5, 1318.5, 1568.0, 2093.0)):
        n = bell(freq, 1.2, 4.5)
        s = int(i * 0.075 * RATE)
        chime[s: s + len(n)] += n * (1 - 0.12 * i)
    out["chime"] = _fade(_norm(chime), 0.01)
    # no: a low, short double tone for a declined rule
    no = np.zeros(int(0.6 * RATE))
    for i, freq in enumerate((330, 247)):
        t = _t(0.28)
        n = (np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * freq * 2 * t)) * np.exp(-t * 11) * np.minimum(1, t / 0.008)
        s = int(i * 0.16 * RATE)
        no[s: s + len(n)] += n
    out["no"] = _fade(_norm(no), 0.01)
    # type: a very light tick for a letter typed on a title card
    t = _t(0.03)
    out["type"] = _fade(_norm(_band(rng.standard_normal(len(t)), 2500, 9000) * np.exp(-t * 300)))
    return out


BUILT = Path(__file__).resolve().parent / "build" / "sfx"  # ElevenLabs sounds from demo/sounds.py, when there


def _read(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(float) / 32768
        x = x.reshape(-1, w.getnchannels()).mean(1)
        if w.getframerate() != RATE:
            x = np.interp(np.arange(0, len(x), w.getframerate() / RATE), np.arange(len(x)), x)
    return _fade(_norm(x), 0.002)


def bank() -> dict[str, np.ndarray]:
    """The ElevenLabs sounds where they exist, the code-made ones otherwise. Keys come in four slightly tuned variants."""
    out = sounds()
    for name in ("click", "pop", "whoosh", "reply", "chime", "no", "type"):
        if (BUILT / f"{name}.wav").exists():
            out[name] = _read(BUILT / f"{name}.wav")
    if (BUILT / "key.wav").exists():
        key = _read(BUILT / "key.wav")
        for k, rate in enumerate((0.95, 0.985, 1.015, 1.05)):
            out[f"key{k}"] = np.interp(np.arange(0, len(key) - 1, rate), np.arange(len(key)), key)
    return out


GAIN = {"click": 0.30, "key": 0.10, "pop": 0.10, "whoosh": 0.16, "reply": 0.20, "chime": 0.26, "no": 0.24,
        "type": 0.045, "zoom": 0.07}


def write(path: Path, stereo: np.ndarray) -> None:
    data = (np.clip(stereo, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data.tobytes())


def track(events: list, seconds: float, path: Path) -> int:
    """Mix (time, kind) events into one stereo track of the given length. Returns how many were placed."""
    sounds_ = bank()
    rng = np.random.default_rng(5)
    n = int(seconds * RATE) + RATE
    mix = np.zeros((n, 2))
    last: dict[str, float] = {}
    placed = 0
    for t, kind in sorted(events):
        if t < 0 or t >= seconds:
            continue
        gap = {"key": 0.045, "type": 0.03, "pop": 0.14}.get(kind, 0.12)
        if t - last.get(kind, -9) < gap:  # sped-up stretches: do not machine-gun
            continue
        last[kind] = t
        name = f"key{rng.integers(4)}" if kind == "key" else "whoosh" if kind == "zoom" else kind
        s = sounds_[name] * GAIN[kind] * (0.85 + 0.3 * rng.random() if kind in ("key", "type", "click") else 1.0)
        pan = {"click": 0.1, "key": -0.05}.get(kind, 0.0) + (rng.random() - 0.5) * 0.1
        i = int(t * RATE)
        j = min(n, i + len(s))
        mix[i:j, 0] += s[: j - i] * (1 - pan)
        mix[i:j, 1] += s[: j - i] * (1 + pan)
        placed += 1
    write(path, mix[: int(seconds * RATE)])
    return placed


def remap(t: float, parts: list) -> float | None:
    """Time in the cut of a moment t of the recording; parts are (start, end, speed) in cut order."""
    out = 0.0
    for a, b, speed in parts:
        if a <= t < b:
            return out + (t - a) / speed
        out += (b - a) / speed
    return None


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=True)
    for name, x in sounds().items():
        write(FOLDER / f"{name}.wav", np.stack([x, x], 1) * 0.8)
        print(f"  demo/sfx/{name}.wav  {len(x) / RATE:.2f}s")

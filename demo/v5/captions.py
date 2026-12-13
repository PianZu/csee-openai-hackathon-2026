"""Captions for video 5, version 2, the way product videos do them: short phrases (a few words at a time, timed by
the narrator's word timings), white on transparent black like Apple's accessibility captions, low in the middle.

    python demo/v5/captions.py demo/build/v5/v5b.captions.json    # make_v2.py calls this; needs playwright

The JSON has the video length and, for each narrator line, when it starts in the video and its voice id. Writes
demo/build/v5/captions.mov: a transparent 1920 x 170 strip, to lay over the bottom of the picture.
"""
import asyncio
import json
import math
import re
import subprocess
import sys
from pathlib import Path

from playwright.async_api import async_playwright

DEMO = Path(__file__).resolve().parents[1]
BUILD = DEMO / "build" / "v5"
FONT = DEMO.parent / "app" / "web" / "fonts" / "geist-normal-latin.woff2"
W, H = 1920, 170
MAX = 34  # characters on screen at once, at most

PAGE = f"""<!DOCTYPE html><html><head><style>
@font-face {{ font-family: Geist; font-weight: 100 900; src: url({FONT.as_uri()}) format("woff2"); }}
html, body {{ margin: 0; background: transparent; }}
body {{ width: {W}px; height: {H}px; display: flex; align-items: flex-end; justify-content: center; }}
.pill {{ margin-bottom: 40px; padding: 7px 18px 9px; border-radius: 8px; background: rgba(0, 0, 0, .72);
  font: 500 34px/1.2 -apple-system, "SF Pro Text", "Helvetica Neue", system-ui, sans-serif; letter-spacing: -.005em;
  color: #fff; -webkit-font-smoothing: antialiased; }}
</style></head><body><div class="pill" id="p"></div></body></html>"""


# the narrator says numbers in words; on screen they are figures
NUMBERS = [(r"\btwelve thousand euros\b", "€12,000"), (r"\bthree thousand\b", "3,000"), (r"\bLotovana\b", "Lotavana"), (r"\btwenty[- ]eight\b", "28"), (r"\bforty[- ]five\b", "45"),
           (r"\bfive hundred\b", "500"), (r"\bninety\b", "90"), (r"\btwenty\b", "20"), (r"\btwo years\b", "2 years"),
           (r"\bMaceralis\b", "Mekoralis")]  # the speech-to-text spelling


def figures(text: str) -> str:
    for pattern, figure in NUMBERS:
        text = re.sub(pattern, figure, text, flags=re.IGNORECASE)
    return text


def phrases(words: list, start: float, dur: float) -> list[tuple[float, float, str]]:
    """Cut a line into short phrases: first at commas and full stops, then a long clause into even parts."""
    clauses, cur = [], []
    for w in words:
        cur.append(w)
        if w["w"][-1] in ".,?!:;":
            clauses.append(cur)
            cur = []
    if cur:
        clauses.append(cur)
    groups = []
    for c in clauses:
        size = len(" ".join(x["w"] for x in c))
        n = math.ceil(size / MAX)
        target, part = size / n, []
        for w in c:
            if part and len(" ".join(x["w"] for x in part + [w])) > target + 4 and n > 1:
                groups.append(part)
                part, n = [], n - 1
                target = len(" ".join(x["w"] for x in c[c.index(w):])) / n
            part.append(w)
        groups.append(part)
    out = []
    for i, g in enumerate(groups):
        a = start + g[0]["s"] - 0.06
        b = start + groups[i + 1][0]["s"] - 0.06 if i + 1 < len(groups) else start + dur + 0.25
        out.append((a, b, figures(" ".join(x["w"] for x in g)).rstrip(".,;:")))
    return out


async def render(texts: list[str]) -> list[Path]:
    folder = BUILD / "captions"
    folder.mkdir(exist_ok=True)
    paths = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        page = await browser.new_page(viewport={"width": W, "height": H})
        html = folder / "pill.html"  # a file, so the page may load the app's font from disk
        html.write_text(PAGE)
        await page.goto(html.as_uri())
        await page.evaluate("document.fonts.load('560 34px Geist')")
        for k, text in enumerate(texts):
            await page.evaluate("t => { const p = document.getElementById('p'); p.textContent = t; p.style.visibility = t ? 'visible' : 'hidden'; }", text)
            path = folder / f"{k:03d}.png"
            await page.screenshot(path=str(path), omit_background=True)
            paths.append(path)
        await browser.close()
    return paths


def main(spec_path: Path):
    spec = json.loads(spec_path.read_text())
    manifest = json.loads((BUILD / "voice" / "manifest.json").read_text())
    cues = []
    for start, sid in spec["lines"]:
        cues += phrases(manifest[sid]["words"], start, manifest[sid]["dur"])
    cues.sort()
    cues = [(a, min(b, cues[i + 1][0]) if i + 1 < len(cues) else b, t) for i, (a, b, t) in enumerate(cues)]
    images = asyncio.run(render([""] + [t for _, _, t in cues]))
    blank, listing, at = images[0], [], 0.0
    for (a, b, _), image in zip(cues, images[1:]):
        if a > at:
            listing.append((blank, a - at))
        listing.append((image, b - max(a, at)))
        at = b
    listing.append((blank, max(0.1, spec["length"] - at)))
    text = "".join(f"file '{p}'\nduration {d:.3f}\n" for p, d in listing) + f"file '{blank}'\n"
    (BUILD / "captions.txt").write_text(text)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(BUILD / "captions.txt"),
                    "-vf", "fps=30,format=rgba", "-c:v", "png", "-t", f"{spec['length']:.3f}", str(BUILD / "captions.mov")], check=True)
    print(f"  captions: {len(cues)} phrases")
    if "-v" in sys.argv:
        print("\n".join(f"  {a:6.2f} {t}" for a, _, t in cues))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

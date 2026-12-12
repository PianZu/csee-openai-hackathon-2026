"""Record the slides of the hook pitch (video 3) in the narrator's time: part A (hook to name, slides 1-6) and
part C (trust to end, slides 7-10). Needs demo/build/v3/voice/manifest.json from demo/v3/voice.py.

    python demo/v3/record.py

Writes demo/build/v3/partA.mp4, partC.mp4 and <part>.said.json (when each sentence starts, in video seconds).
"""
import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from record import Screencast  # noqa: E402

BUILD = DEMO / "build" / "v3"
PARTS = {"partA": (1, 6), "partC": (7, 10)}


async def main():
    manifest = json.loads((BUILD / "voice" / "manifest.json").read_text())
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        page = await browser.new_page(viewport={"width": 1920, "height": 1080})
        for name, (a, b) in PARTS.items():
            await page.goto((DEMO / "v3" / "pitch.html").as_uri())
            await page.evaluate("document.fonts.ready")
            await page.evaluate("m => { window.MANIFEST = m; window.__ev = []; }", manifest)
            if not await page.evaluate(f"Pitch.dark({a})"):
                await page.evaluate("document.body.style.transition='none'; document.body.classList.add('on-light')")
            await asyncio.sleep(0.5)
            cast = Screencast(page, BUILD / f"{name}-frames")
            await cast.start()
            await asyncio.sleep(0.3)
            cast.mark("run")
            result = await page.evaluate(f"Pitch.run({a}, {b})")
            events = await cast.events()
            marks, _ = await cast.stop(BUILD / f"{name}.mp4")
            (BUILD / f"{name}.events.json").write_text(json.dumps(events))
            said = [{"id": s["id"], "t": round(marks["run"] + s["t"] / 1000, 3)} for s in result["said"]]
            (BUILD / f"{name}.said.json").write_text(json.dumps(said, indent=1))
            print(f"  {name}: slides {a}-{b}, {result['total'] / 1000:.1f}s")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

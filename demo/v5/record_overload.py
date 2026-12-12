"""Record the opening of video 5 (demo/v5/overload.html): the planner's screen fills up, then Agnes takes it in.

    python demo/v5/record_overload.py

Writes demo/build/v5/overload.mp4, overload.events.json (pops, clicks and keys, for the sound effects) and
overload.say.json (when each narrator line starts in the video). The steps are timed on the narrator's lines (voice.py).
"""
import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from record import Screencast  # noqa: E402

BUILD = DEMO / "build" / "v5"


def timeline() -> tuple[dict, dict]:
    """When every step happens and every narrator line starts, in seconds from the start, from the lines' lengths."""
    m = json.loads((BUILD / "voice" / "manifest.json").read_text())
    d = {k: v["dur"] for k, v in m.items()}
    say, step = {}, {}
    t = 0.8
    say["o1"] = t; t += d["o1"]
    step["fix1"] = t - 0.1
    t += 2.3                                        # the awkward silence: only the clicks and keys
    say["o2"] = t; step["fix2"] = t + 1.0; t += d["o2"] + 0.3
    say["o3"] = t; t += d["o3"] - 0.6
    step["fix3"] = t; t += 0.8
    say["o4"] = t; t += d["o4"] + 0.6
    say["o5"] = t; t += d["o5"] + 0.7
    step["mail"] = t; say["o6"] = t + 0.1; step["markMail"] = say["o6"] + 0.9; t = say["o6"] + d["o6"] + 0.4
    say["o7"] = t                                   # "A PDF. Meeting notes. A list that says ...": one window per item
    step["pdf"], step["notes"], step["csv"] = t + 0.1, t + 2.5, t + 4.1
    t += d["o7"]
    step["flurry"] = t + 0.1; step["burst"] = t + 0.9
    say["o8"] = step["burst"] + 1.4; t = say["o8"] + d["o8"] + 0.7
    step["coffee"] = t; say["o9"] = t + 0.15; t = say["o9"] + d["o9"] + 0.5
    step["agnes"] = t; say["o10"] = t + 0.3
    say["o11"] = say["o10"] + d["o10"] + 0.8
    step["end"] = say["o11"] + d["o11"] + 1.2
    return step, say


async def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        page = await browser.new_page(viewport={"width": 1920, "height": 1080})
        await page.goto((DEMO / "v5" / "overload.html").as_uri())
        await page.evaluate("document.fonts.ready")
        await page.evaluate("window.__ev = []")
        await asyncio.sleep(0.6)
        cast = Screencast(page, BUILD / "overload-frames")
        await cast.start()
        await asyncio.sleep(0.3)
        step, say = timeline()
        result = await page.evaluate("(plan) => Overload.run(plan)", {k: round(v * 1000) for k, v in step.items()})
        events = await cast.events()
        await cast.stop(BUILD / "overload.mp4")
        (BUILD / "overload.events.json").write_text(json.dumps(events))
        start = next(t for t, kind in events if kind == "start")
        (BUILD / "overload.say.json").write_text(json.dumps({k: round(start + v, 3) for k, v in say.items()}, indent=1))
        print(f"  overload: {result['total'] / 1000:.1f}s, {len(events)} events")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

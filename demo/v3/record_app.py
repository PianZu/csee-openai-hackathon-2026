"""Record the app part of the hook pitch (video 3): the /v2 app with the zooming camera and no text cards.
One mark per spoken beat, so demo/v3/make.py can fit each part to its sentence.

    python demo/v3/record_app.py [--url http://localhost:8010]   # needs a running service; resets it first

Writes demo/build/v3/app.mp4 and app.marks.json.
"""
import asyncio
import importlib.util
import json
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from record import EVENTS, Hand, Screencast, wait_reply  # noqa: E402

spec = importlib.util.spec_from_file_location("story", DEMO / "v2" / "record.py")
story = importlib.util.module_from_spec(spec)
spec.loader.exec_module(story)
focus, wide = story.focus, story.wide

BUILD = DEMO / "build" / "v3"


async def ask(page, hand, cast, text, replies, follow=True):
    await focus(page, ".composer", 1.45, 0.62)
    await hand.click(page.locator("#text"), 0.2)
    await page.keyboard.type(text, delay=26)
    await asyncio.sleep(0.3)
    await hand.click(page.locator("#send"), 0.2)
    await wide(page, 0.5)
    start = time.time()
    if follow:
        await page.wait_for_selector(".rec--working", timeout=20000)
        await asyncio.sleep(0.5)
        await focus(page, ".rec--working", 1.3, 0.45, 0.2)
    kind = await wait_reply(page, replies)
    cast.waits.append([start, time.time()])
    await asyncio.sleep(0.4)
    return kind


async def record(url: str):
    req = urllib.request.Request(url + "/reset", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=30).read()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        await context.add_init_script(story.STAGE)
        await context.add_init_script(EVENTS)
        page = await context.new_page()
        await page.goto(url + "/v2")
        await page.wait_for_selector(".hello")
        await page.evaluate("document.fonts.ready")
        await asyncio.sleep(1)
        cast = Screencast(page, BUILD / "frames")
        hand = Hand(page)
        await cast.start()
        await page.mouse.move(hand.x, hand.y)
        await asyncio.sleep(1.5)
        cast.mark("home")

        # d1: attach the policy and ask
        await focus(page, ".composer", 1.45, 0.62)
        await hand.click(page.locator("#samples-btn"), 0.5)
        await hand.click(page.locator('[data-sample="purchasing_policy_2027.pdf"]'), 0.3)
        await hand.click(page.locator("#text"), 0.2)
        await page.keyboard.type("Attached is our new purchasing policy. Apply the stock rules from it.", delay=26)
        await asyncio.sleep(0.3)
        await hand.click(page.locator("#send"), 0.2)
        cast.mark("sent")
        # d2: the steps come in live
        await wide(page, 0.5)
        start = time.time()
        await page.wait_for_selector(".rec--working", timeout=20000)
        await asyncio.sleep(0.5)
        await focus(page, ".rec--working", 1.3, 0.45, 0.2)
        print("  reply:", await wait_reply(page, 1))
        cast.waits.append([start, time.time()])
        await asyncio.sleep(0.4)
        cast.mark("pdf_done")
        # d3: the proposal
        await focus(page, ".rec .fields", 1.55, 0.5)
        await hand.to(page.locator(".rec .fields > div").first)
        await asyncio.sleep(1.2)
        await hand.to(page.locator(".rec .rules button").first)
        await asyncio.sleep(1.4)
        await focus(page, ".rec .info", 1.5, 0.5)
        await asyncio.sleep(1.2)
        cast.mark("proposal_seen")
        # d4: every step opens, what the model read and the original page
        await wide(page, 0.4)
        await hand.click(page.locator(".rec .tl-row", has_text="Read purchasing_policy"), 1.2)
        await focus(page, "#m-detail", 1.22, 0.3)
        await hand.to(page.locator("#m-detail .text-view"), 0.5, 0.35)
        await hand.wheel(200)
        await asyncio.sleep(0.8)
        await hand.click(page.locator('[data-ftab="orig"]'), 2.2)
        cast.mark("original")
        # d5: the solver and the stock chart
        await wide(page, 0.3)
        await hand.click(page.locator("#m-steps .step-btn", has_text="Solved the whole plan"), 0.9)
        await focus(page, "#m-detail", 1.22, 0.3)
        await hand.to(page.locator("#m-detail .nums"))
        await hand.wheel(330)
        await asyncio.sleep(0.5)
        chart = page.locator("#chart svg")
        for fx in (0.2, 0.45, 0.7, 0.9):
            await hand.to(chart, fx, 0.5)
            await asyncio.sleep(0.25)
        await asyncio.sleep(0.5)
        cast.mark("chart")
        # d6: approve
        await wide(page, 0.3)
        await hand.click(page.locator(".modal-head [data-close]"), 0.5)
        await focus(page, ".rec-actions", 1.5, 0.6)
        await hand.click(page.locator('[data-action="approve"]'), 1.4)
        await wide(page, 0.9)
        cast.mark("approved")
        # d7: missing data, Agnes asks
        print("  reply:", await ask(page, hand, cast, "Keep 45 days of safety stock for products from Thailand, and 20 days for all others.", 2))
        await focus(page, ".rec .agnes-text", 1.55, 0.5)
        await asyncio.sleep(2.4)
        cast.mark("gap_done")
        # d8: the answer, then the proposal
        await wide(page, 0.3)
        n = 3
        kind = await ask(page, hand, cast, "Mekoralis Trading is in Vietnam, and TH means Thailand. A product counts as from Thailand if at least one of its suppliers is there.", n)
        print("  reply:", kind)
        while kind in ("question", "data_gap") and n < 5:
            n += 1
            kind = await ask(page, hand, cast, "At least one supplier in Thailand is enough. Please apply it.", n)
            print("  reply:", kind)
        await focus(page, ".rec .rules", 1.5, 0.5)
        await asyncio.sleep(2.2)
        cast.mark("answer_done")
        # d9: an impossible rule
        await wide(page, 0.3)
        print("  reply:", await ask(page, hand, cast, "Keep 90 days of safety stock for every product.", n + 1))
        await focus(page, ".rec .agnes-text", 1.55, 0.5)
        await asyncio.sleep(2.6)
        cast.mark("decline_done")
        await asyncio.sleep(0.6)

        events = await cast.events()
        marks, waits = await cast.stop(BUILD / "app.mp4")
        (BUILD / "app.marks.json").write_text(json.dumps({"marks": marks, "waits": waits, "events": events}, indent=1))
        await browser.close()


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    url = sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else "http://localhost:8010"
    asyncio.run(record(url))


if __name__ == "__main__":
    main()

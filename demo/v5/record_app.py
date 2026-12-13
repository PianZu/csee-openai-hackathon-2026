"""Record the app part of video 5: the planner UI at / (the current look), with the zooming camera of video 2.
One mark per spoken beat, so demo/v5/make.py can fit each part to its sentence.

    demo/v5/record_app.py --url http://localhost:8012   # needs a running service that you may reset; resets it first

Beats: the purchasing policy PDF (proposal, the quoted sentence and the rule as JSON, approve), the Thailand rule with
the missing country (question, answer, proposal), 90 days that no warehouse holds (decline), and bonus track A
(the habits panel, propose the Mekoralis habit, approve). Writes demo/build/v5/app.mp4 and app.marks.json.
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
wide = story.wide

# The page is filmed at 1920 x 1080 with the app zoomed 1.5x, so it lays out like a 1280 x 720 screen but stays sharp.
# Under CSS zoom, mouse positions and the camera's moves are in screen pixels: divide them by the zoom.
ZOOM = 1.5
STAGE = (story.STAGE
         .replace("(() => {", "(() => {\n  const Z = () => parseFloat(document.documentElement.style.zoom) || 1;", 1)
         .replace("translate(${e.clientX - 3}px, ${e.clientY - 2}px)", "translate(${e.clientX / Z() - 3}px, ${e.clientY / Z() - 2}px)")
         .replace("left:${e.clientX - 18}px;top:${e.clientY - 18}px", "left:${e.clientX / Z() - 18}px;top:${e.clientY / Z() - 18}px")
         .replace("document.body.style.transform = `translate(${x}px, ${y}px) scale(${s})`;",
                  "document.body.style.transform = `translate(${x / Z()}px, ${y / Z()}px) scale(${s})`;")
         # calmer camera: slower, softer moves
         .replace("transition: transform 1.15s cubic-bezier(.65,0,.35,1)", "transition: transform 1.5s cubic-bezier(.45,0,.2,1)"))
assert STAGE.count("/ Z()") == 6, STAGE.count("/ Z()")


class StillHand(Hand):
    """The pointer of record.py, but the page itself never scrolls. Playwright scrolls a target into view when the
    camera's push-in has moved it out of the frame; on this page that scrolled the whole document, and the camera
    then showed the empty space below the app (version 3, at 1:21). Only the chat list may scroll."""

    async def to(self, locator, dx=0.5, dy=0.5):
        await locator.scroll_into_view_if_needed()
        moved = await self.page.evaluate("(() => { const m = scrollX || scrollY; if (m) scrollTo(0, 0); return m; })()")
        if moved:
            print("  (page had scrolled, set back)")
        box = await locator.bounding_box()
        tx, ty = box["x"] + box["width"] * dx, box["y"] + box["height"] * dy
        steps = 28
        for i in range(1, steps + 1):
            e = 1 - (1 - i / steps) ** 3
            await self.page.mouse.move(self.x + (tx - self.x) * e, self.y + (ty - self.y) * e)
            await asyncio.sleep(0.014)
        self.x, self.y = tx, ty
        await asyncio.sleep(0.12)


GENTLE = 0.3  # every zoom is a third of the old one: 1.5x becomes 1.15x, a calm push-in


# The UI is still changing: anything only looked at may be gone in a new version. Then the camera and the pointer
# skip it instead of stopping the recording. Clicks that move the story on (send, approve, propose) stay strict.
async def focus(page, selector, scale, ay=0.5, settle=1.25):
    if await page.locator(selector).count():
        await story.focus(page, selector, 1 + (scale - 1) * GENTLE, ay, settle)
    else:
        print(f"  (nothing at {selector}, camera stays)")
        await asyncio.sleep(settle)


async def look(page, hand, selector, dx=0.5, pause=1.0):
    target = page.locator(selector)
    if await target.count():
        await hand.to(target.last if selector.startswith(".rec") else target.first, dx)
    else:
        print(f"  (nothing at {selector})")
    await asyncio.sleep(pause)

BUILD = DEMO / "build" / "v5"


def call(url, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + path, data=data, headers={"Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


async def send(page, hand, cast, text, replies):
    await focus(page, ".composer", 1.45, 0.62)
    await hand.click(page.locator("#text"), 0.2)
    await page.keyboard.type(text, delay=24)
    await asyncio.sleep(0.3)
    await hand.click(page.locator("#send"), 0.2)
    await wide(page, 0.5)
    start = time.time()
    try:
        await page.wait_for_selector(".rec--working", timeout=20000)
        await asyncio.sleep(0.4)
        await focus(page, ".rec--working", 1.3, 0.45, 0.2)
    except Exception:
        pass
    kind = await wait_reply(page, replies)
    cast.waits.append([start, time.time()])
    await asyncio.sleep(0.4)
    return kind


async def record(url: str):
    call(url, "/reset", {})
    call(url, "/plan", timeout=600)  # the basic plan is ready before the camera runs
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        await context.add_init_script(STAGE)
        # the side bar stays collapsed (icons only): the chat sits in the middle as in version 2, and the camera's
        # push-ins never cut through the side bar's labels
        await context.add_init_script("localStorage.setItem('agnes-side', 'closed')")
        await context.add_init_script(f"addEventListener('DOMContentLoaded', () => {{ document.documentElement.style.zoom = {ZOOM}; }})")
        await context.add_init_script(EVENTS)
        page = await context.new_page()
        await page.goto(url + "/")
        await page.wait_for_selector(".hello")
        # Headless Chrome redraws the glass blur slowly (about 250 ms per mouse move): the recording leaves it out.
        await page.add_style_tag(content="*, *::before, *::after { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }")
        # the "is live" toast reads like a developer note: not in the video (the "Approved R1 · now live" line stays)
        await page.add_style_tag(content=".toast { display: none !important; }")
        await page.evaluate("addEventListener('scroll', () => { if (scrollX || scrollY) scrollTo(0, 0); })")
        # vh and vw grow with the page zoom: give back the sizes of a 1280 x 720 screen
        await page.add_style_tag(content=f".app {{ height: calc(100vh / {ZOOM}) !important; }} .aura {{ zoom: calc(1 / {ZOOM}); }} "
                                         f"body.home .dock {{ padding-bottom: calc(12vh / {ZOOM}) !important; }}")
        await page.evaluate("document.fonts.ready")
        await page.wait_for_function("S && !S.busy", timeout=600000)
        await asyncio.sleep(1.5)
        cast = Screencast(page, BUILD / "frames")
        hand = StillHand(page)
        hand.x, hand.y = 960, 600
        await cast.start()
        await page.mouse.move(hand.x, hand.y)
        await asyncio.sleep(1.2)
        cast.mark("home")

        # d1: attach the policy and ask
        await focus(page, ".composer", 1.45, 0.62)
        await hand.click(page.locator("#attach"), 0.5)
        await hand.click(page.locator('[data-sample="purchasing_policy_2027.pdf"]'), 0.3)
        await hand.click(page.locator("#text"), 0.2)
        await page.keyboard.type("Attached is our new purchasing policy. Apply the stock rules from it.", delay=24)
        await asyncio.sleep(0.3)
        cast.mark("typed")  # in the video, the filmed finger presses the key here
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
        # d3: the proposal: the rule, the cost, where it moves
        await wide(page, 0.3)
        await focus(page, ".rec .rules", 1.6, 0.4)
        await look(page, hand, ".rec .rules .rrow", 0.4, 1.0)
        await focus(page, ".rec .impact", 1.5, 0.5)
        await look(page, hand, ".rec .impact .imp-big", 0.3, 1.2)
        await look(page, hand, ".rec .impact .imp-drivers", 0.3, 1.0)
        cast.mark("proposal_seen")
        # d4: every step opens: the sentence it read, the rule as JSON
        await wide(page, 0.4)
        await hand.click(page.locator(".rec .wh button.link[data-open-run]").last, 1.0)
        await page.wait_for_selector("#m-steps .step-btn", timeout=10000)
        await hand.click(page.locator("#m-steps .step-btn", has_text="Read the rule"), 0.8)
        await focus(page, "#m-body .box", 1.45, 0.45, 0.9)
        await look(page, hand, "#m-body .box .quote", 0.6, 1.2)
        await hand.click(page.locator("#m-body summary", has_text="Rule entry as JSON").first, 0.4)
        await page.locator("#m-body .box pre.json").first.scroll_into_view_if_needed()
        await focus(page, "#m-body .box", 1.4, 0.5, 1.0)
        await asyncio.sleep(1.4)
        cast.mark("quote_done")
        # d5: approve
        await wide(page, 0.3)
        await hand.click(page.locator("#modal .modal-head [data-close]"), 0.5)
        await focus(page, ".rec-actions, .prop-actions", 1.5, 0.6)
        await hand.click(page.locator('[data-action="approve"]').last, 1.6)
        await wide(page, 0.9)
        cast.mark("approved")
        # d6: missing data, Agnes asks
        print("  reply:", await send(page, hand, cast, "Keep 45 days of safety stock for products from Thailand, and 20 days for all others.", 2))
        await focus(page, ".rec .agnes-text", 1.55, 0.5)
        await asyncio.sleep(2.4)
        cast.mark("gap_done")
        # d7: the answer, then the proposal
        await wide(page, 0.3)
        n = 3
        kind = await send(page, hand, cast, "Mekoralis Trading is in Vietnam, and TH means Thailand. A product counts as from Thailand if at least one of its suppliers is there.", n)
        print("  reply:", kind)
        while kind in ("question", "data_gap") and n < 5:
            n += 1
            kind = await send(page, hand, cast, "At least one supplier in Thailand is enough. Please apply it.", n)
            print("  reply:", kind)
        await focus(page, ".rec .rules", 1.5, 0.5)
        await asyncio.sleep(2.0)
        cast.mark("answer_done")
        # d8: an impossible rule
        await wide(page, 0.3)
        n += 1
        print("  reply:", await send(page, hand, cast, "Keep 90 days of safety stock for every product.", n))
        await focus(page, ".rec .agnes-text", 1.55, 0.5)
        await asyncio.sleep(2.6)
        cast.mark("decline_done")
        # d9: the habits from the planner log
        await wide(page, 0.4)
        await hand.click(page.locator("#habits-btn"), 1.0)
        await focus(page, ".habits .habit", 1.35, 0.4, 1.0)
        await look(page, hand, ".habits .habit .habit-count", 0.3, 1.6)
        cast.mark("habits_seen")
        # d10: propose the Mekoralis habit, it goes through the same checks, approve
        n += 1
        await hand.click(page.locator('[data-habit-propose="rounding-mekoralis-trading-500"]'), 0.3)
        await wide(page, 0.5)
        start = time.time()
        try:
            await page.wait_for_selector(".rec--working", timeout=20000)
            await asyncio.sleep(0.4)
            await focus(page, ".rec--working", 1.3, 0.45, 0.2)
        except Exception:
            pass
        print("  reply:", await wait_reply(page, n))
        cast.waits.append([start, time.time()])
        await asyncio.sleep(0.4)
        await wide(page, 0.3)
        await focus(page, ".rec .rules", 1.5, 0.45, 1.4)
        await focus(page, ".rec-actions, .prop-actions", 1.5, 0.6)
        await hand.click(page.locator('[data-action="approve"]').last, 1.6)
        await wide(page, 1.2)
        cast.mark("habit_done")
        await asyncio.sleep(0.6)

        # d11: bonus track B, news: Agnes assesses the six items, says why the drought in Thailand is a risk for the
        # plan, and drafts the inquiries to the suppliers (never sent)
        COCO = "2027-01-05_thai_coconut_harvest"
        await hand.click(page.locator("#signals-btn"), 0.8)
        await page.wait_for_selector("[data-sig-assess-all]", timeout=600000)
        start = time.time()
        await hand.click(page.locator("[data-sig-assess-all]"), 0.3)
        await page.wait_for_function("!document.querySelector('[data-sig-assess], [data-sig-assess-all]')", timeout=600000)
        cast.waits.append([start, time.time()])
        await asyncio.sleep(0.8)
        await hand.click(page.locator(f'details[data-k="news-{COCO}"] > summary'), 0.6)
        await focus(page, f'details[data-k="news-{COCO}"]', 1.3, 0.4, 0.8)
        await look(page, hand, f'details[data-k="news-{COCO}"] .why', 0.5, 2.0)
        await wide(page, 0.3)
        await hand.click(page.locator(f'details[data-k="drafts-{COCO}"] > summary'), 0.6)
        await hand.click(page.locator(f'details[data-k="draft-{COCO}--1"] > summary'), 0.6)
        await focus(page, f'details[data-k="draft-{COCO}--1"]', 1.3, 0.4, 0.8)
        await asyncio.sleep(1.6)
        cast.mark("drafts_seen")
        # d12: the prepared reply of Lotavana: Agnes finds the limit, proposes it through the same checks, approve
        await wide(page, 0.3)
        start = time.time()
        await hand.click(page.locator('[data-open-reply="reply_lotavana_foods"]').first, 0.3)
        await page.wait_for_selector("[data-cand-propose]", timeout=600000)
        cast.waits.append([start, time.time()])
        await asyncio.sleep(0.6)
        await focus(page, "[data-cand-propose]", 1.3, 0.6, 0.6)
        await look(page, hand, ".habit", 0.5, 1.6)
        n += 1
        await hand.click(page.locator("[data-cand-propose]").first, 0.3)
        await wide(page, 0.5)
        start = time.time()
        try:
            await page.wait_for_selector(".rec--working", timeout=20000)
            await asyncio.sleep(0.4)
            await focus(page, ".rec--working", 1.3, 0.45, 0.2)
        except Exception:
            pass
        print("  reply:", await wait_reply(page, n))
        cast.waits.append([start, time.time()])
        await asyncio.sleep(0.4)
        await wide(page, 0.3)
        await focus(page, ".rec .rules", 1.5, 0.45, 1.4)
        await focus(page, ".rec-actions, .prop-actions", 1.5, 0.6)
        await hand.click(page.locator('[data-action="approve"]').last, 1.6)
        await wide(page, 1.2)
        cast.mark("signal_done")
        await asyncio.sleep(0.6)

        events = await cast.events()
        wall = time.time() - cast.t0
        marks, waits = await cast.stop(BUILD / "app.mp4")
        # Chrome's frame times ran about 6 % fast against the clock on a busy machine, so marks taken by the clock
        # drift away from the picture. Stretch them onto the video's own timeline.
        video = sum(float(x.split()[1]) for x in (BUILD / "frames" / "list.txt").read_text().splitlines() if x.startswith("duration "))
        k = video / wall
        print(f"  frame clock / wall clock: {k:.4f}")
        marks = {n: round(t * k, 3) for n, t in marks.items()}
        waits = [[round(a * k, 3), round(b * k, 3)] for a, b in waits]
        events = [[round(t * k, 3), kind] for t, kind in events]
        (BUILD / "app.marks.json").write_text(json.dumps({"marks": marks, "waits": waits, "events": events, "scale": k}, indent=1))
        await page.screenshot(path=str(BUILD / "last.png"))
        await browser.close()


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    url = sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else "http://localhost:8012"
    asyncio.run(record(url))


if __name__ == "__main__":
    main()

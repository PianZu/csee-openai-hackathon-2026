"""Record the demo: the real app driven like a planner would, and the pitch slides.

    python demo/record.py app  [--url http://localhost:8010]   # needs a running service; resets it first
    python demo/record.py deck

Frames come from Chrome's screencast (sharp text, 1920 x 1080) and become build/<name>.mp4.
The app recording also writes build/app.marks.json: named moments and the stretches where Agnes was working,
so make.py can speed up waiting without speeding up clicks and typing.
"""
import asyncio
import base64
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

DEMO = Path(__file__).resolve().parent
BUILD = DEMO / "build"
SLIDES = 7
SLIDE_SECONDS = 22

# A visible mouse pointer and click ripple: headless screencasts do not show the system cursor.
CURSOR = """
(() => {
  localStorage.setItem('agnes-theme', 'light');
  addEventListener('DOMContentLoaded', () => {
    const c = document.createElement('div');
    c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;transform:translate(-100px,-100px);will-change:transform';
    c.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22" style="filter:drop-shadow(0 1px 2px rgba(0,0,0,.35))"><path d="M3 2l14 9.5-6.2 1.2L14 19.5l-2.6 1.1-3.3-6.8L3 18.2z" fill="#111" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    document.body.append(c);
    addEventListener('mousemove', e => { c.style.transform = `translate(${e.clientX - 3}px, ${e.clientY - 2}px)`; }, true);
    addEventListener('mousedown', e => {
      const r = document.createElement('div');
      r.style.cssText = `position:fixed;left:${e.clientX - 18}px;top:${e.clientY - 18}px;width:36px;height:36px;border-radius:50%;background:rgba(47,91,234,.25);z-index:2147483646;pointer-events:none;transform:scale(.3);opacity:1;transition:transform .45s cubic-bezier(.2,.7,.2,1),opacity .45s ease`;
      document.body.append(r);
      requestAnimationFrame(() => { r.style.transform = 'scale(1.4)'; r.style.opacity = '0'; });
      setTimeout(() => r.remove(), 600);
    }, true);
  });
})();
"""


# What happens on screen, for the sound effects: clicks, keys, new steps, answers. Times are epoch seconds,
# the same clock as the screencast frames.
EVENTS = r"""
(() => {
  window.__ev = [];
  const now = () => Date.now() / 1000;
  const log = (kind, dt = 0) => __ev.push([now() + dt, kind]);
  window.__log = log;
  addEventListener('mousedown', e => {
    log('click');
    if (e.target.closest && e.target.closest('[data-action="approve"]')) log('chime', 0.35);
  }, true);
  addEventListener('keydown', () => log('key'), true);
  addEventListener('DOMContentLoaded', () => {
    new MutationObserver(list => {
      let pop = false;
      for (const m of list) for (const n of m.addedNodes) {
        if (n.nodeType !== 1) continue;
        if (n.matches('.step.enter') || n.querySelector('.step.enter')) pop = true;
        const item = n.closest ? n.closest('.item.fresh') : null;
        if (item && n === item && !n.querySelector('.live, .rec--working, .hello')) {
          if (n.querySelector('.msg--agnes, .rec')) log(n.querySelector('.rec--decline, .pill--err') ? 'no' : 'reply');
        }
      }
      if (pop) log('pop');
    }).observe(document.documentElement, { subtree: true, childList: true });
  });
})();
"""


class Screencast:
    """Collects screencast frames with their times and turns them into a constant-rate video."""

    def __init__(self, page, folder: Path):
        self.page, self.folder = page, folder
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        self.frames: list[tuple[float, str]] = []
        self.marks: dict[str, float] = {}
        self.waits: list[list[float]] = []

    async def start(self):
        self.cdp = await self.page.context.new_cdp_session(self.page)
        await self._fit_window()
        self.cdp.on("Page.screencastFrame", self._frame)
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 1920, "maxHeight": 1080})
        self.t0 = time.time()

    async def _probe(self) -> tuple[int, int]:
        """The size of what the screencast sees, in page pixels."""
        got = asyncio.get_running_loop().create_future()

        def frame(params):
            if not got.done():
                got.set_result((params["metadata"]["deviceWidth"], params["metadata"]["deviceHeight"]))
            asyncio.ensure_future(self.cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]}))

        self.cdp.on("Page.screencastFrame", frame)
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 30, "maxWidth": 1920, "maxHeight": 1080})
        size = await asyncio.wait_for(got, 15)
        await self.cdp.send("Page.stopScreencast")
        self.cdp.remove_listener("Page.screencastFrame", frame)
        return round(size[0]), round(size[1])

    async def _fit_window(self):
        """Headless Chrome films its window, not the page: about 87 px of the height go to an invisible toolbar, and the
        frames came out 1280 x 633 for a 1280 x 720 page, stretched to 16:9 later. Make the window fit the page exactly."""
        vp = self.page.viewport_size
        window = (await self.cdp.send("Browser.getWindowForTarget"))["windowId"]
        for _ in range(3):
            size = await self._probe()
            if size == (vp["width"], vp["height"]):
                return
            bounds = (await self.cdp.send("Browser.getWindowBounds", {"windowId": window}))["bounds"]
            await self.cdp.send("Browser.setWindowBounds", {"windowId": window, "bounds": {
                "width": bounds["width"] + vp["width"] - size[0], "height": bounds["height"] + vp["height"] - size[1]}})
            await self.page.set_viewport_size(vp)
            await asyncio.sleep(0.3)
        print(f"  warning: the screencast sees {size}, not the page's {vp['width']} x {vp['height']}")

    def _frame(self, params):
        name = f"{len(self.frames):06d}.jpg"
        (self.folder / name).write_bytes(base64.b64decode(params["data"]))
        self.frames.append((params["metadata"].get("timestamp") or time.time(), name))
        asyncio.ensure_future(self.cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]}))

    async def events(self) -> list:
        """The page's logged events as (seconds into the video, kind)."""
        first = self.frames[0][0]
        return [[round(t - first, 3), kind] for t, kind in await self.page.evaluate("window.__ev || []")]

    def mark(self, name: str):
        self.marks[name] = time.time() - self.t0
        print(f"  {self.marks[name]:6.1f}s  {name}")

    async def stop(self, out: Path):
        await asyncio.sleep(0.3)
        await self.cdp.send("Page.stopScreencast")
        end = time.time()
        lines, first = [], self.frames[0][0]
        for k, (t, name) in enumerate(self.frames):
            nxt = self.frames[k + 1][0] if k + 1 < len(self.frames) else end
            lines += [f"file '{name}'", f"duration {max(0.001, nxt - t):.4f}"]
        lines.append(f"file '{self.frames[-1][1]}'")
        (self.folder / "list.txt").write_text("\n".join(lines) + "\n")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "list.txt",
                        "-vf", "fps=30,scale=1920:1080:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset", "medium",
                        "-crf", "14", str(out)], cwd=self.folder, check=True)
        # The video starts at the first frame: marks are kept relative to t0, waits as clock times.
        shift = first - self.t0
        return ({k: round(v - shift, 3) for k, v in self.marks.items()},
                [[round(a - first, 3), round(b - first, 3)] for a, b in self.waits])


class Hand:
    """Moves the visible pointer smoothly, like a person."""

    def __init__(self, page):
        self.page, self.x, self.y = page, 640, 400

    async def to(self, locator, dx=0.5, dy=0.5):
        await locator.scroll_into_view_if_needed()
        box = await locator.bounding_box()
        tx, ty = box["x"] + box["width"] * dx, box["y"] + box["height"] * dy
        steps = 28
        for i in range(1, steps + 1):
            p = i / steps
            e = 1 - (1 - p) ** 3
            await self.page.mouse.move(self.x + (tx - self.x) * e, self.y + (ty - self.y) * e)
            await asyncio.sleep(0.014)
        self.x, self.y = tx, ty
        await asyncio.sleep(0.12)

    async def click(self, locator, pause=0.5):
        await self.to(locator)
        await self.page.mouse.down()
        await asyncio.sleep(0.06)
        await self.page.mouse.up()
        await asyncio.sleep(pause)

    async def wheel(self, dy, steps=12):
        for _ in range(steps):
            await self.page.mouse.wheel(0, dy / steps)
            await asyncio.sleep(0.03)


async def wait_reply(page, count: int, limit=900):
    """Wait until Agnes has answered `count` messages; returns the type of the last reply."""
    t = time.time()
    while time.time() - t < limit:
        state = await page.evaluate("S && {busy: S.busy, replies: S.log.filter(m => m.role === 'agnes').map(m => m.type)}")
        if state and not state["busy"] and len(state["replies"]) >= count:
            await asyncio.sleep(0.3)
            return state["replies"][-1]
        await asyncio.sleep(0.25)
    raise TimeoutError("Agnes did not answer in time")


async def say(page, hand, cast, text, replies):
    box = page.locator("#text")
    await hand.click(box, 0.2)
    await page.keyboard.type(text, delay=28)
    await asyncio.sleep(0.35)
    await hand.click(page.locator("#send"), 0.1)
    start = time.time()
    kind = await wait_reply(page, replies)
    cast.waits.append([start, time.time()])
    return kind


async def record_app(url: str):
    req = urllib.request.Request(url + "/reset", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=30).read()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        await context.add_init_script(CURSOR)
        await context.add_init_script(EVENTS)
        page = await context.new_page()
        await page.goto(url + "/")
        await page.wait_for_selector(".hello")
        await page.evaluate("document.fonts.ready")
        await asyncio.sleep(1)
        cast = Screencast(page, BUILD / "app-frames")
        hand = Hand(page)
        await cast.start()
        await page.mouse.move(hand.x, hand.y)
        cast.mark("start")
        await asyncio.sleep(3.0)
        cast.mark("home")

        # 1. A rule from a PDF, with the steps live in the chat
        await hand.click(page.locator("#samples-btn"), 0.6)
        await hand.click(page.locator('[data-sample="purchasing_policy_2027.pdf"]'), 0.4)
        await hand.click(page.locator("#text"), 0.2)
        await page.keyboard.type("Attached is our new purchasing policy. Apply the stock rules from it.", delay=28)
        await asyncio.sleep(0.4)
        await hand.click(page.locator("#send"), 0.1)
        cast.mark("sent_pdf")
        t_wait = time.time()
        shot = False
        while True:
            state = await page.evaluate("S && {busy: S.busy, n: S.log.filter(m => m.role === 'agnes').length, steps: document.querySelectorAll('.live-steps .step.done').length}")
            if not shot and state and state["steps"] >= 6:
                (DEMO / "deck" / "shots").mkdir(exist_ok=True)
                await page.screenshot(path=str(DEMO / "deck" / "shots" / "live.png"))
                shot = True
            if state and not state["busy"] and state["n"] >= 1:
                break
            await asyncio.sleep(0.25)
        await asyncio.sleep(0.4)
        cast.waits.append([t_wait, time.time()])
        cast.mark("pdf_done")
        await asyncio.sleep(1.2)
        await hand.to(page.locator(".prop-nums .big"))
        await asyncio.sleep(2.0)
        await hand.to(page.locator('[data-action="approve"]'))
        await asyncio.sleep(1.2)

        # 2. Open the steps: what the model read, next to the original file
        await hand.click(page.locator(".steps-link").last, 1.2)
        cast.mark("modal")
        await hand.click(page.locator("#m-steps .step-btn", has_text="Read purchasing_policy"), 1.8)
        await hand.to(page.locator("#m-detail .text-view"), 0.5, 0.3)
        await hand.wheel(260)
        await asyncio.sleep(1.4)
        await hand.click(page.locator('[data-ftab="orig"]'), 3.6)
        cast.mark("read_done")

        # 3. The rule as data, the data checks, the solver and the impact
        await hand.click(page.locator("#m-steps .step-btn", has_text="Matched the rule"), 1.6)
        await hand.to(page.locator("#m-detail .box"), 0.5, 0.5)
        await hand.wheel(420)
        await asyncio.sleep(1.8)
        await hand.click(page.locator("#m-steps .step-btn", has_text="Solved the whole plan"), 1.6)
        await hand.to(page.locator("#m-detail .nums"), 0.5, 0.5)
        await hand.wheel(330)
        await asyncio.sleep(0.8)
        chart = page.locator("#chart svg")
        for fx in (0.15, 0.35, 0.55, 0.75, 0.9):
            await hand.to(chart, fx, 0.5)
            await asyncio.sleep(0.25)
        await asyncio.sleep(1.0)
        cast.mark("solve_done")

        # 4. Approve
        await hand.click(page.locator(".modal-head [data-close]"), 0.8)
        await hand.click(page.locator('[data-action="approve"]'), 2.6)
        cast.mark("approved")

        # 5. Missing data: Agnes asks instead of guessing
        kind = await say(page, hand, cast, "Keep 45 days of safety stock for products from Thailand, and 20 days for all others.", 2)
        print("  reply:", kind)
        await asyncio.sleep(3.0)
        cast.mark("gap_done")

        # 6. The planner answers; Agnes proposes only now
        kind = await say(page, hand, cast, "Mekoralis Trading is in Vietnam, and TH means Thailand. A product counts as from Thailand if at least one of its suppliers is there.", 3)
        print("  reply:", kind)
        n = 3
        while kind in ("question", "data_gap") and n < 5:
            await asyncio.sleep(1.5)
            n += 1
            kind = await say(page, hand, cast, "At least one supplier in Thailand is enough. Please apply it.", n)
            print("  reply:", kind)
        await asyncio.sleep(1.0)
        if await page.locator(".prop-nums .big").count():
            await hand.to(page.locator(".prop-nums .big").last)
        await asyncio.sleep(2.4)
        cast.mark("answer_done")

        # 7. An impossible rule: Agnes declines and says why
        kind = await say(page, hand, cast, "Keep 90 days of safety stock for every product.", n + 1)
        print("  reply:", kind)
        await asyncio.sleep(3.5)
        cast.mark("decline_done")
        await asyncio.sleep(1.0)

        events = await cast.events()
        marks, waits = await cast.stop(BUILD / "app.mp4")
        (BUILD / "app.marks.json").write_text(json.dumps({"marks": marks, "waits": waits, "events": events}, indent=1))
        await browser.close()


async def record_deck():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        page = await context.new_page()
        only = [int(a) for a in sys.argv[2:] if a.isdigit()]
        for n in only or range(1, SLIDES + 1):
            await page.goto((DEMO / "deck" / "index.html").as_uri() + f"?rec&n={n}")
            await page.evaluate("document.fonts.ready")
            await page.wait_for_load_state("networkidle")
            dark = await page.evaluate(f"Deck.dark({n})")
            await page.evaluate(f"document.body.style.transition='none'; document.body.classList.toggle('on-dark', {str(dark).lower()})")
            cast = Screencast(page, BUILD / f"slide{n}-frames")
            await cast.start()
            await asyncio.sleep(0.2)
            await page.evaluate(f"Deck.go({n})")
            await asyncio.sleep(SLIDE_SECONDS)
            await cast.stop(BUILD / f"slide{n}.mp4")
            print(f"  slide {n}")
        await browser.close()


def main():
    BUILD.mkdir(exist_ok=True)
    what = sys.argv[1] if len(sys.argv) > 1 else "app"
    url = sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else "http://localhost:8010"
    asyncio.run(record_app(url) if what == "app" else record_deck())


if __name__ == "__main__":
    main()

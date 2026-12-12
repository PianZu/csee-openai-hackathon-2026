"""Record the Langfuse video (video 4): the real local Langfuse UI, one clip per voice line.

    python demo/langfuse/record.py [--shots]     # after voice.py; needs the local Langfuse on :3000

Every scene is its own screencast (1920 x 1080 from a 1440 x 810 page at 4/3 scale) that lasts exactly
LEAD + its voice + TAIL, so make.py only has to lay the voice on top. The pointer, the typed cards and the camera
come from demo/v2/record.py (STAGE), the clicks for the sound effects from demo/record.py (EVENTS).
The traces and experiments are found by what they are (case text, run names), not by hand-copied ids.
--shots only takes stills at the key moments, to check the framing without recording.
"""
import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demo"
sys.path[:0] = [str(DEMO), str(DEMO / "v2")]
from record import EVENTS, Hand, Screencast  # noqa: E402
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("v2record", DEMO / "v2" / "record.py")
v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v2)
STAGE = v2.STAGE

BUILD = DEMO / "build" / "langfuse"
VOICE = BUILD / "voice"
STATE = BUILD / "state.json"
BASE = "http://localhost:3000"
PROJECT = "/project/agnes"
LEAD, TAIL, END = 0.25, 0.3, 1.0
TEMPO = 1.07  # the voice a touch faster, so the video stays under a minute

# Extra helpers on top of STAGE: find the smallest element that holds a text, and zoom onto it.
FIND = r"""
(() => {
  addEventListener('DOMContentLoaded', () => {
    const css = document.createElement('style');
    css.textContent = `
      #note { position: fixed; left: 50%; bottom: 46px; transform: translate(-50%, 24px); z-index: 2147483641; opacity: 0;
        transition: opacity .35s ease, transform .45s cubic-bezier(.2,.7,.2,1); pointer-events: none;
        background: rgba(255,255,255,.97); border-radius: 18px; padding: 20px 34px; box-shadow: 0 24px 60px -18px rgba(0,0,0,.35);
        font: 600 34px/1.35 Geist, system-ui, sans-serif; letter-spacing: -.02em; color: #141416; white-space: nowrap; }
      #note.on { opacity: 1; transform: translate(-50%, 0); }
      #note .k { display: inline-block; width: 120px; color: #8e8e96; font-weight: 500; }
      #note .ok { color: #1f8a4c; } #note .bad { color: #d92d20; }
      .lf-ok { outline: 3px solid #1f8a4c !important; outline-offset: 3px; border-radius: 4px; background: rgba(31,138,76,.09) !important; }
      .lf-mark { outline: 3px solid #d92d20 !important; outline-offset: 3px; border-radius: 4px;
        background: rgba(217,45,32,.10) !important; color: #b42318 !important; transition: outline-color .3s; }`;
    document.head.append(css);
    const note = document.createElement('div');
    note.id = 'note';
    document.documentElement.append(note);
  });
  window.note = html => { const n = document.getElementById('note'); n.innerHTML = html; n.classList.add('on'); window.__log && __log('whoosh'); };
  window.unnote = () => document.getElementById('note').classList.remove('on');
  window.okMark = el => { el.classList.add('lf-ok'); window.__log && __log('pop'); };
  window.mark = el => { el.classList.add('lf-mark'); window.__log && __log('pop'); };
  window.findText = (t, last = false) => {
    const hits = [];
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
    while (walk.nextNode()) {
      const el = walk.currentNode;
      if (!el.textContent.includes(t) || el.closest('#story')) continue;
      if ([...el.children].some(c => c.textContent.includes(t))) continue;
      const r = el.getBoundingClientRect();
      if (r.width && r.height) hits.push(el);
    }
    return last ? hits[hits.length - 1] : hits[0];
  };
  window.findKey = (key, value) => {  // a JSON-tree row "key: value" in the output pane, the last one on the page
    const rows = [...document.querySelectorAll('body *')].filter(el => el.textContent.trim() === key && el.children.length === 0);
    const good = rows.filter(el => { const row = el.parentElement && el.parentElement.parentElement; return row && row.textContent.includes(value); });
    return good[good.length - 1];
  };
})();
"""


def api(path: str):
    env = dict(line.split("=", 1) for line in (ROOT / "observability" / "local-client.env").read_text().splitlines()
               if "=" in line and not line.startswith("#"))
    auth = base64.b64encode(f"{env['LANGFUSE_PUBLIC_KEY']}:{env['LANGFUSE_SECRET_KEY']}".encode()).decode()
    req = urllib.request.Request(BASE + path, headers={"Authorization": "Basic " + auth})
    return json.load(urllib.request.urlopen(req, timeout=30))


def run_id(log: str) -> str:
    return re.search(r"baseline=([0-9a-f]+)", (BUILD / log).read_text()).group(1)


def ex08_trace_run1() -> str:
    """The ex-08 message of the first experiment: the earliest agnes-message about the Brenkhof thread."""
    data = api("/api/public/v2/observations?name=agnes-message&limit=200&fields=core,basic,io")["data"]
    hits = sorted((o for o in data if "Brenkhof and make sure" in str(o.get("input"))), key=lambda o: o["startTime"])
    return hits[0]["traceId"]


def voices() -> dict[str, float]:
    """Make the slightly faster voice files once and return their lengths."""
    manifest = json.loads((VOICE / "manifest.json").read_text())
    out = {}
    for sid in manifest:
        src, fast = VOICE / f"{sid}.wav", VOICE / f"{sid}.fast.wav"
        if not fast.exists() or fast.stat().st_mtime < max(src.stat().st_mtime, Path(__file__).stat().st_mtime):
            # Pauses inside a line shortened to about a quarter second, then a touch faster.
            pauses = "silenceremove=stop_periods=-1:stop_duration=0.3:stop_threshold=-38dB:stop_silence=0.24"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", f"{pauses},atempo={TEMPO}",
                            "-ar", "48000", "-ac", "2", str(fast)], check=True)
        out[sid] = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                         str(fast)], capture_output=True, text=True).stdout)
    return out


class Director:
    def __init__(self, page, durations, shots: bool):
        self.page, self.dur, self.shots = page, durations, shots
        self.hand = Hand(page)
        self.scenes = []

    async def settle(self, url: str):
        await self.page.goto(BASE + url)
        await self.page.wait_for_load_state("networkidle")
        await self.page.evaluate("document.fonts.ready")
        await asyncio.sleep(1.2)

    async def start(self, sid: str):
        self.sid, self.t0 = sid, time.time()
        if not self.shots:
            self.cast = Screencast(self.page, BUILD / f"frames-{sid}")
            await self.cast.start()
            await self.page.mouse.move(self.hand.x, self.hand.y)

    async def still(self, name: str):
        if self.shots:
            (BUILD / "shots").mkdir(exist_ok=True)
            await self.page.screenshot(path=str(BUILD / "shots" / f"rec-{self.sid}-{name}.png"))

    async def end(self, last=False):
        target = LEAD + self.dur[self.sid] + TAIL + (END if last else 0)
        spent = time.time() - self.t0
        if spent > target + 0.05:
            print(f"  ! scene {self.sid} ran {spent - target:.1f}s over its voice")
        if self.shots:
            print(f"  {self.sid}: {spent:.1f}s of actions, voice slot {target:.1f}s")
            return
        await asyncio.sleep(max(0, target - spent))
        events = await self.cast.events()
        await self.cast.stop(BUILD / f"scene-{self.sid}.mp4")
        await self.page.evaluate("window.__ev = []")
        # Chrome stamps the first frame with the time it was painted, which can be seconds before the scene began:
        # make.py skips that much, so the clip starts when the scene did (event times count from the first frame).
        skip = max(0.0, self.t0 - self.cast.frames[0][0])
        self.scenes.append({"id": self.sid, "events": events, "target": round(target, 3), "skip": round(skip, 3)})
        print(f"  {self.sid}: {target:.1f}s")

    # camera and pointer
    async def zoom_text(self, text, scale, ay=0.5, last=False, settle=1.2):
        ok = await self.page.evaluate("([t, s, a, l]) => { const el = findText(t, l); if (!el) return false;"
                                      " el.scrollIntoView({block: 'center'}); focusOn(el, s, a); return true; }",
                                      [text, scale, ay, last])
        if not ok:
            raise RuntimeError(f"text not on screen: {text}")
        await asyncio.sleep(settle)

    async def wide(self, settle=1.0):
        await self.page.evaluate("wide()")
        await asyncio.sleep(settle)

    async def point(self, text, exact=True, pause=0.4):
        loc = self.page.get_by_text(text, exact=exact).first
        await self.hand.to(loc)
        await asyncio.sleep(pause)

    async def click(self, text, exact=True, pause=0.6):
        await self.hand.click(self.page.get_by_text(text, exact=exact).first, pause)

    async def card(self, html, sub="", hold=1.0, speed=26):
        await self.page.evaluate("([h, s, v]) => card(h, s, v)", [html, sub, speed])
        await asyncio.sleep(hold)


async def no_auto_compare(page):
    """The baseline alone: if Langfuse picked a comparison run by itself, switch that off."""
    await asyncio.sleep(1.0)
    if "c=" in page.url.split("?", 1)[-1]:
        await page.get_by_text("Auto-select comparison", exact=True).click()
        await asyncio.sleep(0.6)
        await page.goto(re.sub(r"[&?]c=[^&]+", "", page.url))
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(1.0)


async def collapse_filters(page):
    """Hide the experiments' filter column, so both runs' score columns fit."""
    for label in ("Collapse filters", "Collapse sidebar"):
        button = page.get_by_label(label)
        if await button.count() and await button.first.is_visible():
            await button.first.click()
            await asyncio.sleep(0.6)


async def main(shots: bool):
    durations = voices()
    run1, run2 = run_id("experiment.log"), run_id("experiment2.log")
    trace = ex08_trace_run1()
    print(f"run 1 {run1}, run 2 {run2}, ex-08 trace {trace}")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 810}, device_scale_factor=4 / 3,
                                            storage_state=str(STATE))
        for script in (STAGE, EVENTS, FIND):
            await context.add_init_script(script)
        page = await context.new_page()
        d = Director(page, durations, shots)
        experiments = f"{PROJECT}/experiments/results?baseline={run1}"

        # c1 (the app clip) is cut by make.py from the existing app recording.
        trace_url = f"{PROJECT}/traces/{trace}"

        # c2: the customer's requirement, a card over the trace (loaded behind it for the next scene)
        await d.settle(trace_url)
        if "sign-in" in page.url:
            sys.exit("Not signed in: run demo/langfuse/peek.py once.")
        d.hand.x, d.hand.y = 1180, 40  # park the pointer where it opens no hover card
        await page.mouse.move(d.hand.x, d.hand.y)
        await d.start("c2")
        await asyncio.sleep(0.15)
        await d.card("Trust is the requirement.", "Never pass off a wrong plan as right.", hold=0.2)
        await d.still("card")
        await d.end()

        # g: black box to glass box: what Agnes read, what each model call cost, every step on a timeline
        await d.start("g")
        await d.card("From black box to glass box.", "Every step Agnes takes, traced in Langfuse", hold=2.0)
        await page.evaluate("uncard()")
        await asyncio.sleep(0.6)
        await d.click("read_attachment", pause=0.3)
        await page.evaluate("() => okMark(findText('is closed for maintenance'))")
        await asyncio.sleep(1.4)
        await d.still("read")
        await d.click("agent-llm", pause=1.5)
        await d.still("llm")
        await d.click("Timeline", pause=0.3)
        await d.zoom_text("Show labels", 1.7, 0.08, settle=1.6)
        await d.still("timeline")
        await d.end()

        # e: the dataset run, filtered live to the turns that failed
        await d.settle(experiments)
        await no_auto_compare(page)
        await collapse_filters(page)
        d.hand.x, d.hand.y = 1180, 40
        await page.mouse.move(d.hand.x, d.hand.y)
        await d.start("e")
        await asyncio.sleep(0.6)
        await d.hand.click(page.locator("[contenteditable]").first, 0.2)
        await page.keyboard.type("scores.turns_passed:<1", delay=24)
        await page.keyboard.press("Enter")
        await asyncio.sleep(0.4)
        await page.keyboard.press("Escape")
        await asyncio.sleep(1.0)
        # Mark the turns_passed row of each listed case (not the summary): the share of its turns that passed.
        await page.evaluate("""() => [...document.querySelectorAll('body *')].filter(e => !e.children.length
            && e.textContent.trim() === 'turns_passed').forEach(label => {
              let row = label.parentElement;
              while (row && !/\\d\\.\\d\\d/.test(row.textContent)) row = row.parentElement;
              if (row && !row.textContent.includes('AVG') && row.textContent.length < 40) mark(row);
            })""")
        await asyncio.sleep(0.4)
        await page.evaluate("() => { const m = [...document.querySelectorAll('.lf-mark')]; if (m.length) focusOn(m[m.length - 1], 1.3, .7); }")
        await asyncio.sleep(1.2)
        await d.still("two")
        await d.end()

        # k: the answer looked right; the trace shows where the rule flipped
        await d.settle(trace_url)
        await d.click("agnes-message", pause=0.3)
        await d.click("reply", pause=0.6)
        d.hand.x, d.hand.y = 1180, 40
        await page.mouse.move(d.hand.x, d.hand.y)
        await d.start("k")
        await asyncio.sleep(0.1)
        await page.evaluate("() => okMark(findText('I understood:', true))")
        await d.zoom_text("I understood:", 1.55, 0.35, last=True, settle=2.6)
        await d.still("said")
        await d.wide(0.3)
        await d.click("resolve", pause=0.2)
        await d.click("Raw", pause=0.4)
        ok = await page.evaluate("""() => {
            const el = [...document.querySelectorAll('.json-view--property')].filter(e => e.textContent === 'complement'
              && e.getBoundingClientRect().height > 0).pop();
            if (!el) return false;
            el.scrollIntoView({block: 'center'});
            focusOn(el, 1.9, .42);
            setTimeout(() => mark(el.parentElement), 900);
            return true; }""")
        if not ok:
            raise RuntimeError("complement row not found")
        await asyncio.sleep(2.6)
        await d.still("complement")
        await page.evaluate("""() => note('<span class=k>Said</span><span class=ok>weeks 4–5</span><br>'
            + '<span class=k>Saved</span><span class=bad>weeks 1–3, 6–13</span>')""")
        await asyncio.sleep(1.5)
        await d.still("said-saved")
        await d.end()

        # x: the fix, in big numbers, then the two runs side by side
        await d.settle(f"{experiments}&c={run2}")
        await collapse_filters(page)
        await d.start("x")
        await d.card('<span style="font-size:30px;font-weight:500;color:#8e8e96">One prompt line</span><br>'
                     '<span style="font-size:96px">3 → 0</span><br>'
                     '<span style="font-size:24px;font-weight:500;color:#8e8e96">closures read the wrong way round, in 60 runs each</span><br>'
                     '<span style="font-size:96px">0.87 → 0.99</span><br>'
                     '<span style="font-size:24px;font-weight:500;color:#8e8e96">average case points, all 17 test cases</span>', hold=3.4)
        await d.still("numbers")
        await page.evaluate("uncard()")
        await asyncio.sleep(0.5)
        await d.zoom_text("+0.12", 1.4, 0.3, settle=1.5)
        await d.still("compare")
        await d.end()

        # end card
        await d.start("end")
        await d.card("Trust you can check.", "Every rule traced back to its source &nbsp;·&nbsp; Agnes × Langfuse", hold=0.3)
        await d.still("end")
        await d.end(last=True)

        if not shots:
            (BUILD / "scenes.json").write_text(json.dumps(d.scenes, indent=1))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main("--shots" in sys.argv))

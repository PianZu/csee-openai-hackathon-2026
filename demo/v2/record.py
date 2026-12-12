"""Record the story video (second style): the /v2 app driven like a planner would, with short sentences typed onto
a white card between the scenes and a camera that zooms smoothly onto what matters, all inside one recording.

    python demo/v2/record.py [--url http://localhost:8010]   # needs a running service; resets it first

Writes demo/build/v2/story.mp4 and story.marks.json (the stretches where Agnes was working, for make.py to shorten),
plus a few stills in demo/build/v2/shots to check the look.
"""
import asyncio
import json
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

DEMO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO))
from record import EVENTS, Hand, Screencast, wait_reply  # noqa: E402

BUILD = DEMO / "build" / "v2"

# Pointer, typed cards and camera. They hang on <html>, outside <body>, so the camera zoom does not move them.
STAGE = r"""
(() => {
  localStorage.setItem('agnes-theme', 'light');
  addEventListener('DOMContentLoaded', () => {
    const css = document.createElement('style');
    css.textContent = `
      body { transform-origin: 0 0; transition: transform 1.15s cubic-bezier(.65,0,.35,1); will-change: transform; }
      #story { position: fixed; inset: 0; z-index: 2147483640; background: #fbfbf8; display: grid; place-items: center;
        opacity: 0; transition: opacity .35s ease; pointer-events: none; }
      #story.on { opacity: 1; }
      #story p { margin: 0 8vw; font: 600 44px/1.18 Geist, system-ui, sans-serif; letter-spacing: -.03em; color: #141416; text-align: center;
        text-wrap: balance; }
      #story .ch { opacity: 0; transition: opacity .18s ease; }
      #story .ch.on { opacity: 1; }
      #story.on ~ #pointer { opacity: 0; }
      #pointer { transition: opacity .3s; }
      #story small { display: block; margin-top: 18px; font: 450 19px/1.4 Geist, system-ui, sans-serif; letter-spacing: -.005em; color: #8e8e96; }
      #story .orb { display: block; margin: 0 auto 30px; width: 84px; height: 84px; border-radius: 50%;
        background: radial-gradient(circle at 34% 28%, #f1fff0 0 6%, #8ee59a 22%, #2fae55 52%, #11733a 82%, #0b5129 100%);
        box-shadow: 0 18px 36px -12px rgba(17,115,58,.55), inset 0 -8px 16px rgba(0,0,0,.18); }
      #story .muted { color: #a3a3aa; }`;
    document.head.append(css);
    const story = document.createElement('div');
    story.id = 'story';
    document.documentElement.append(story);
    const c = document.createElement('div');
    c.id = 'pointer';
    c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;transform:translate(-100px,-100px);will-change:transform';
    c.innerHTML = '<svg width="24" height="24" viewBox="0 0 22 22" style="filter:drop-shadow(0 1px 2px rgba(0,0,0,.35))"><path d="M3 2l14 9.5-6.2 1.2L14 19.5l-2.6 1.1-3.3-6.8L3 18.2z" fill="#111" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    document.documentElement.append(c);
    addEventListener('mousemove', e => { c.style.transform = `translate(${e.clientX - 3}px, ${e.clientY - 2}px)`; }, true);
    addEventListener('mousedown', e => {
      const r = document.createElement('div');
      r.style.cssText = `position:fixed;left:${e.clientX - 18}px;top:${e.clientY - 18}px;width:36px;height:36px;border-radius:50%;background:rgba(47,174,85,.28);z-index:2147483646;pointer-events:none;transform:scale(.3);opacity:1;transition:transform .45s cubic-bezier(.2,.7,.2,1),opacity .45s ease`;
      document.documentElement.append(r);
      requestAnimationFrame(() => { r.style.transform = 'scale(1.4)'; r.style.opacity = '0'; });
      setTimeout(() => r.remove(), 600);
    }, true);

    // The camera: zoom so that an element sits in the middle, never showing past the page edge.
    window.cam = { s: 1, x: 0, y: 0 };
    window.focusOn = (el, s, ay = .5) => {
      const W = innerWidth, H = innerHeight, r = el.getBoundingClientRect();
      const ux = (r.left - cam.x) / cam.s, uy = (r.top - cam.y) / cam.s, uw = r.width / cam.s, uh = r.height / cam.s;
      let x = W / 2 - (ux + uw / 2) * s, y = H * ay - (uy + uh * ay) * s;
      x = Math.min(0, Math.max(W - W * s, x)); y = Math.min(0, Math.max(H - H * s, y));
      Object.assign(cam, { s, x, y });
      document.body.style.transform = `translate(${x}px, ${y}px) scale(${s})`;
      window.__log && __log('zoom');
    };
    window.wide = () => { Object.assign(cam, { s: 1, x: 0, y: 0 }); document.body.style.transform = 'translate(0px, 0px) scale(1)'; };

    // A typed card: words appear letter by letter.
    window.card = async (html, sub = '', speed = 34) => {
      const p = document.createElement('p');
      const holder = document.createElement('div');
      holder.innerHTML = html;
      const pieces = [];
      const walk = (node, into) => {
        for (const n of [...node.childNodes]) {
          if (n.nodeType === 3) for (const ch of n.textContent) { const s = document.createElement('span'); s.className = 'ch'; s.textContent = ch; into.append(s); pieces.push(s); }
          else { const copy = n.cloneNode(false); into.append(copy); walk(n, copy); }
        }
      };
      walk(holder, p);
      story.innerHTML = '';
      story.append(p);
      if (sub) { const sm = document.createElement('small'); sm.innerHTML = sub; sm.style.opacity = 0; sm.style.transition = 'opacity .5s'; p.append(sm); }
      story.classList.add('on');
      window.__log && __log('whoosh');
      await new Promise(r => setTimeout(r, 380));
      for (const s of pieces) { s.classList.add('on'); if (s.textContent.trim() && window.__log) __log('type'); await new Promise(r => setTimeout(r, s.textContent === ' ' ? speed * .6 : speed)); }
      const sm = p.querySelector('small'); if (sm) sm.style.opacity = 1;
    };
    window.uncard = () => story.classList.remove('on');
  });
})();
"""


async def card(page, cast, html, hold=1.6, sub=""):
    await page.evaluate("([h, s]) => card(h, s)", [html, sub])
    await asyncio.sleep(hold)
    await page.evaluate("uncard()")
    await asyncio.sleep(0.45)


async def focus(page, selector, scale, ay=0.5, settle=1.25):
    await page.evaluate("([s, k, a]) => { const all = document.querySelectorAll(s); focusOn(all[all.length - 1], k, a); }", [selector, scale, ay])
    await asyncio.sleep(settle)


async def wide(page, settle=1.25):
    await page.evaluate("wide()")
    await asyncio.sleep(settle)


async def shot(page, name):
    (BUILD / "shots").mkdir(parents=True, exist_ok=True)
    await page.screenshot(path=str(BUILD / "shots" / f"{name}.png"))


async def type_and_send(page, hand, cast, text, replies, zoom=True):
    if zoom:
        await focus(page, ".composer", 1.45, 0.62)
    await hand.click(page.locator("#text"), 0.2)
    await page.keyboard.type(text, delay=30)
    await asyncio.sleep(0.4)
    await hand.click(page.locator("#send"), 0.2)
    await wide(page, 0.6)
    start = time.time()
    # Follow the record while its steps come in.
    await page.wait_for_selector(".rec--working", timeout=20000)
    await asyncio.sleep(0.6)
    await focus(page, ".rec--working", 1.3, 0.45, 0.2)
    kind = await wait_reply(page, replies)
    cast.waits.append([start, time.time()])
    await asyncio.sleep(0.5)
    return kind


async def record(url: str):
    req = urllib.request.Request(url + "/reset", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=30).read()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        await context.add_init_script(STAGE)
        await context.add_init_script(EVENTS)
        page = await context.new_page()
        await page.goto(url + "/v2")
        await page.wait_for_selector(".hello")
        await page.evaluate("document.fonts.ready")
        await asyncio.sleep(1)
        cast = Screencast(page, BUILD / "frames")
        hand = Hand(page)
        await page.evaluate("card('')")
        await cast.start()
        await page.mouse.move(hand.x, hand.y)
        cast.mark("start")

        # Act 1: the problem, in two lines
        await card(page, cast, "Every purchase plan follows rules.", 1.5)
        await card(page, cast, 'Most of them live in <span class="muted">emails, PDFs and people\'s heads.</span>', 1.9)
        await card(page, cast, "Meet Agnes.", 0.9)
        await asyncio.sleep(1.6)
        await shot(page, "home")
        cast.mark("home")

        # Act 2: a rule from a PDF
        await focus(page, ".composer", 1.45, 0.62)
        await hand.click(page.locator("#samples-btn"), 0.6)
        await hand.click(page.locator('[data-sample="purchasing_policy_2027.pdf"]'), 0.4)
        kind = await type_and_send(page, hand, cast, "Attached is our new purchasing policy. Apply the stock rules from it.", 1, zoom=False)
        print("  reply:", kind)
        await shot(page, "proposal")
        await focus(page, ".rec .fields", 1.55, 0.5)
        await hand.to(page.locator(".rec .fields > div").first)
        await asyncio.sleep(1.4)
        await card(page, cast, "28 days of stock for pantry.", 1.6, "Read from the policy. About €11,000 more.")
        await focus(page, ".rec .tl", 1.35, 0.5)
        await hand.to(page.locator(".rec .tl .tl-row").nth(2))
        await asyncio.sleep(1.2)
        cast.mark("pdf_done")

        # Act 3: every step opens
        await card(page, cast, "Every step opens.", 1.2)
        await wide(page, 0.4)
        await hand.click(page.locator(".rec .tl-row", has_text="Read purchasing_policy"), 1.4)
        await shot(page, "sheet")
        await focus(page, "#m-detail", 1.22, 0.3)
        await hand.to(page.locator("#m-detail .text-view"), 0.5, 0.35)
        await hand.wheel(220)
        await asyncio.sleep(1.0)
        await hand.click(page.locator('[data-ftab="orig"]'), 2.6)
        await card(page, cast, "Down to the page it read.", 1.3)
        await wide(page, 0.3)
        await hand.click(page.locator("#m-steps .step-btn", has_text="Solved the whole plan"), 1.0)
        await focus(page, "#m-detail", 1.22, 0.3)
        await hand.to(page.locator("#m-detail .nums"))
        await hand.wheel(330)
        await asyncio.sleep(0.6)
        chart = page.locator("#chart svg")
        for fx in (0.2, 0.45, 0.7, 0.9):
            await hand.to(chart, fx, 0.5)
            await asyncio.sleep(0.25)
        await asyncio.sleep(0.6)
        cast.mark("sheet_done")

        # Act 4: approve
        await card(page, cast, "Nothing goes live until the planner says so.", 1.4)
        await wide(page, 0.3)
        await hand.click(page.locator(".modal-head [data-close]"), 0.6)
        await focus(page, ".rec-actions", 1.5, 0.6)
        await hand.click(page.locator('[data-action="approve"]'), 1.8)
        await wide(page, 0.8)
        cast.mark("approved")

        # Act 5: missing data, a question, a clear answer
        await card(page, cast, "A harder one.", 1.0)
        kind = await type_and_send(page, hand, cast, "Keep 45 days of safety stock for products from Thailand, and 20 days for all others.", 2)
        print("  reply:", kind)
        await focus(page, ".rec .info", 1.5, 0.5)
        await asyncio.sleep(1.6)
        await shot(page, "gap")
        await card(page, cast, "One supplier has no country.", 1.0)
        await card(page, cast, "Agnes doesn't guess. It asks.", 1.4)
        await wide(page, 0.4)
        n = 3
        kind = await type_and_send(page, hand, cast, "Mekoralis Trading is in Vietnam, and TH means Thailand. A product counts as from Thailand if at least one of its suppliers is there.", n)
        print("  reply:", kind)
        while kind in ("question", "data_gap") and n < 5:
            n += 1
            kind = await type_and_send(page, hand, cast, "At least one supplier in Thailand is enough. Please apply it.", n)
            print("  reply:", kind)
        await focus(page, ".rec .rules", 1.5, 0.5)
        await asyncio.sleep(2.2)
        cast.mark("answer_done")

        # Act 6: an impossible rule
        await card(page, cast, "And a rule no warehouse can hold?", 1.2)
        await wide(page, 0.3)
        kind = await type_and_send(page, hand, cast, "Keep 90 days of safety stock for every product.", n + 1)
        print("  reply:", kind)
        await focus(page, ".rec .agnes-text", 1.55, 0.5)
        await asyncio.sleep(2.0)
        await shot(page, "decline")
        await card(page, cast, "Agnes says no. And why.", 1.4)
        cast.mark("decline_done")

        # Act 7: the result and the close
        await card(page, cast, "99.9 % on all 17 test cases.", 1.8, "Rules stored as data. Same rules, same plan.")
        await page.evaluate("""card('<span class="orb"></span>Teach it once.<br>Agnes keeps the rules.', 'Spherecast challenge · CSEE × OpenAI Hackathon Munich 2026')""")
        await asyncio.sleep(5.2)
        cast.mark("end")

        events = await cast.events()
        marks, waits = await cast.stop(BUILD / "story.mp4")
        (BUILD / "story.marks.json").write_text(json.dumps({"marks": marks, "waits": waits, "events": events}, indent=1))
        await browser.close()


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    url = sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else "http://localhost:8010"
    asyncio.run(record(url))


if __name__ == "__main__":
    main()

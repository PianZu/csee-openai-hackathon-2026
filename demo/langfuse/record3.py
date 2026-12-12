"""Record the final Langfuse video: what we build (a diagram), why we trace it, the closure bug Langfuse caught, the fix.

    python demo/langfuse/voice.py 3 && python demo/langfuse/record3.py [--shots] && python demo/langfuse/make3.py

The voice comes one sentence per line (voice3.json); SCENES groups the sentences into the scenes, and each visual beat
waits for the start of its sentence, so picture and words stay in step. The intro is demo/langfuse/intro.html, the rest
the local Langfuse UI with the runs that already exist (nothing of Agnes runs again). Uses record.py's Director and
helpers; writes into demo/build/langfuse/v3/.
Facts on screen: experiment 1 score 0.8786, experiment 2 0.9884 (experiment.log, experiment2.log); closures read the
wrong way round 3 of 60 before the prompt fix, 0 of 60 after (closure_ab.run1.json + closure_ab.json).
"""
import asyncio
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("lfrecord", HERE / "record.py")
rec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rec)

RUN1, RUN2 = rec.run_id("experiment.log"), rec.run_id("experiment2.log")
V3 = rec.BUILD / "v3"
rec.BUILD, rec.VOICE = V3, V3 / "voice"
rec.TAIL, rec.END = 0.2, 0.7  # a little tighter than the earlier cuts, to stay under a minute
VOICE = rec.VOICE
TEMPO = 1.1
GAP = 0.12  # silence between two sentences of one scene
SCENES = [("intro", ["i1", "i2", "i3", "i4", "i5", "b1", "b2"]), ("exp", ["x1"]), ("trace", ["x2", "x3", "x4", "x5"]),
          ("fix", ["x6"]), ("outro", ["end"])]
PROJECT, STATE = rec.PROJECT, rec.STATE

GREY = 'style="font-size:{}px;font-weight:500;color:#8e8e96"'


def seconds(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                capture_output=True, text=True).stdout)


def voices():
    """Each sentence trimmed (silence before and after, pauses inside to a quarter second) and a touch faster; then
    the sentences of a scene joined with a short gap. Returns scene lengths and where each sentence starts."""
    trim = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.03"
    pauses = "silenceremove=stop_periods=-1:stop_duration=0.3:stop_threshold=-38dB:stop_silence=0.24"
    fast = {}
    for part in json.loads((VOICE / "manifest.json").read_text()):
        src, out = VOICE / f"{part}.wav", VOICE / f"{part}.fast.wav"
        if not out.exists() or out.stat().st_mtime < max(src.stat().st_mtime, Path(__file__).stat().st_mtime):
            chain = f"{trim},areverse,{trim},areverse,{pauses},atempo={TEMPO}"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", chain, "-ar", "48000", "-ac", "2",
                            str(out)], check=True)
        fast[part] = seconds(out)
    durations, starts = {}, {}
    for sid, parts in SCENES:
        out, at, inputs, graph = VOICE / f"{sid}.fast.wav", 0.0, [], ""
        for k, part in enumerate(parts):
            starts[part] = (at, fast[part])
            at += fast[part] + GAP
            inputs += ["-i", str(VOICE / f"{part}.fast.wav")]
            graph += f"[{k}:a]apad=pad_dur={GAP if k < len(parts) - 1 else 0}[p{k}];"
        graph += "".join(f"[p{k}]" for k in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[a]"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "[a]", "-ar", "48000",
                        "-ac", "2", str(out)], check=True)
        durations[sid] = seconds(out)
    return durations, starts


class Director(rec.Director):
    starts: dict

    async def at(self, part: str, frac: float = 0.0):
        """Wait for a point in a sentence: its start, or a share of its length."""
        start, length = self.starts[part]
        wait = self.t0 + rec.LEAD + start + frac * length - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        elif wait < -0.25:
            print(f"  ! {part} {frac:.2f}: {-wait:.1f}s late")


async def park(d):
    d.hand.x, d.hand.y = 1180, 40
    await d.page.mouse.move(d.hand.x, d.hand.y)


async def node(d, text, pause):
    loc = d.page.get_by_text(text, exact=True).first
    await loc.scroll_into_view_if_needed()
    await d.hand.click(loc, pause)


async def wide_click(d, text, pause=0.2):
    """Zoom out and click a node of the trace tree in one move: where the node will be once the camera is back at 1x
    is known while still zoomed in, so the pointer travels during the zoom and clicks when it has settled."""
    pos = await d.page.evaluate("""t => {
        const els = [...document.querySelectorAll('body *')].filter(e => !e.children.length && e.textContent.trim() === t);
        for (const el of els) {
          el.scrollIntoView({block: 'nearest'});
          const r = el.getBoundingClientRect();
          const x = (r.left + r.width / 2 - cam.x) / cam.s, y = (r.top + r.height / 2 - cam.y) / cam.s;
          if (r.height > 0 && x < 560) return [x, y];
        }
        return null; }""", text)
    if not pos:
        raise RuntimeError(f"tree node not found: {text}")
    t0 = time.time()
    await d.page.evaluate("wide()")
    x0, y0, steps = d.hand.x, d.hand.y, 30
    for i in range(1, steps + 1):
        e = 1 - (1 - i / steps) ** 3
        await d.page.mouse.move(x0 + (pos[0] - x0) * e, y0 + (pos[1] - y0) * e)
        await asyncio.sleep(0.02)
    d.hand.x, d.hand.y = pos
    await asyncio.sleep(max(0.0, 1.2 - (time.time() - t0)))
    await d.page.mouse.down()
    await asyncio.sleep(0.06)
    await d.page.mouse.up()
    await asyncio.sleep(pause)


async def main(shots: bool):
    durations, starts = voices()
    durations["trace"] += 0.4  # the Said / Saved card stays a moment after the voice, to be read without sound
    trace = rec.ex08_trace_run1()
    print(f"run 1 {RUN1}, run 2 {RUN2}, ex-08 trace {trace}; voice {sum(durations.values()):.1f}s")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 810}, device_scale_factor=4 / 3,
                                            storage_state=str(STATE))
        for script in (rec.STAGE, rec.EVENTS, rec.FIND):
            await context.add_init_script(script)
        page = await context.new_page()
        d = Director(page, durations, shots)
        d.starts = starts
        beat = lambda n: page.evaluate(f"beat({n})")  # noqa: E731

        # intro: what we build, built up with the words; then the step that has to be exactly right, and Langfuse around it
        await page.goto((HERE / "intro.html").as_uri())
        await page.evaluate("document.fonts.ready")
        await asyncio.sleep(0.8)
        d.hand.x, d.hand.y = 1500, 900  # pointer off the stage
        await d.start("intro")
        await d.at("i1", 0.05); await beat(1)
        await d.at("i2", 0.1); await beat(2)
        await d.at("i3", 0.05); await beat(3)
        await d.at("i3", 0.42); await beat(3.1)
        await d.at("i3", 0.58); await beat(3.2)
        await d.at("i3", 0.76); await beat(3.3)
        await d.still("rules")
        await d.at("i4", 0.0); await beat(4)
        await d.at("i4", 0.08); await beat(4.1)
        await d.at("i4", 0.3); await beat(4.2)
        await d.at("i4", 0.62); await beat(4.3)
        await d.at("i4", 0.78); await beat(4.4)
        await d.at("i5", 0.1); await beat(5)
        await d.still("plan")
        await d.at("b1", 0.1); await beat(6)
        await d.at("b2", 0.25); await beat(7)
        await d.at("b2", 0.6); await beat(7.1)
        await d.still("langfuse")
        await d.end()

        # exp: one test run was green; the Langfuse experiment shows two cases that failed
        await d.settle(f"{PROJECT}/experiments/results?baseline={RUN1}")
        if "sign-in" in page.url:
            sys.exit("Not signed in: run demo/langfuse/peek.py once.")
        await rec.no_auto_compare(page)
        await rec.collapse_filters(page)
        await park(d)
        await d.start("exp")
        await asyncio.sleep(0.3)
        await d.hand.click(page.locator("[contenteditable]").first, 0.15)
        await page.keyboard.type("scores.turns_passed:<1", delay=16)
        await page.keyboard.press("Enter")
        await asyncio.sleep(0.3)
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.8)
        await page.evaluate("""() => [...document.querySelectorAll('body *')].filter(e => !e.children.length
            && e.textContent.trim() === 'turns_passed').forEach(label => {
              let row = label.parentElement;
              while (row && !/\\d\\.\\d\\d/.test(row.textContent)) row = row.parentElement;
              if (row && !row.textContent.includes('AVG') && row.textContent.length < 40) mark(row);
            })""")
        await asyncio.sleep(0.3)
        await page.evaluate("() => { const m = [...document.querySelectorAll('.lf-mark')]; if (m.length) focusOn(m[m.length - 1], 1.3, .7); }")
        await d.still("two")
        await d.end()

        # trace: the email, the dates the tool got right, the step that flipped the rule, what the answer said
        await d.settle(f"{PROJECT}/traces/{trace}")
        await park(d)
        await d.start("trace")
        await d.at("x2", 0.2)
        await node(d, "read_attachment", 0.2)
        await page.evaluate("() => okMark(findText('is closed for maintenance'))")
        await d.zoom_text("is closed for maintenance", 1.5, 0.45, settle=0.9)
        await d.still("email")
        await d.at("x2", 0.78)
        await wide_click(d, "weeks_for_dates")
        await d.at("x3", 0.0)
        await page.evaluate("() => okMark(findText('Weeks 4, 5 overlap'))")
        await d.zoom_text("Weeks 4, 5 overlap", 1.35, 0.4, settle=0.9)
        await d.still("weeks")
        await d.at("x3", 0.62)  # the clicks to the flipped step take a moment: start them as the dates sentence ends
        await wide_click(d, "resolve", pause=0.1)
        await d.click("Raw", pause=0.6)
        ok = await page.evaluate("""() => {
            const el = [...document.querySelectorAll('.json-view--property')].filter(e => e.textContent === 'complement'
              && e.getBoundingClientRect().height > 0).pop();
            if (!el) return false;
            el.scrollIntoView({block: 'center'});
            focusOn(el, 1.9, .42);
            setTimeout(() => mark(el.parentElement), 300);
            return true; }""")
        if not ok:
            raise RuntimeError("complement row not found")
        await asyncio.sleep(1.0)
        await d.still("flipped")
        await d.at("x5", 0.38)
        await d.card('<span style="color:#8e8e96;font-weight:500">Said</span>&nbsp; <span style="color:#1f8a4c">weeks 4–5</span><br>'
                     '<span style="color:#8e8e96;font-weight:500">Saved</span>&nbsp; <span style="color:#d92d20">every week except 4–5</span>',
                     "The answer read right. The saved rule did the opposite.", hold=0.2, speed=12)
        await d.still("said-saved")
        await d.end()

        # fix: the two experiments side by side, then the numbers
        await d.settle(f"{PROJECT}/experiments/results?baseline={RUN1}&c={RUN2}")
        await rec.collapse_filters(page)
        await park(d)
        await d.start("fix")
        await asyncio.sleep(0.2)
        await page.evaluate("() => okMark(findText('+0.08'))")
        await d.zoom_text("+0.08", 1.25, 0.3, settle=0.2)
        await d.still("compare")
        await d.at("x6", 0.3)
        await d.card('<span style="font-size:30px;font-weight:500;color:#8e8e96">One prompt line</span><br>'
                     '<span style="font-size:92px">3 of 60 → 0 of 60</span><br>'
                     f'<span {GREY.format(24)}>closures read the wrong way round, before → after</span><br>'
                     '<span style="font-size:92px">0.88 → 0.99</span><br>'
                     f'<span {GREY.format(24)}>official test score, all 17 cases</span>', hold=0.2, speed=6)
        await d.still("numbers")
        await d.end()

        # outro: calm end card
        await d.start("outro")
        await d.card("Agnes × Langfuse", "Spherecast challenge &nbsp;·&nbsp; CSEE × OpenAI Hackathon Munich 2026", hold=0.2, speed=24)
        await d.still("end")
        await d.end(last=True)

        if not shots:
            (V3 / "scenes.json").write_text(json.dumps(d.scenes, indent=1))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main("--shots" in sys.argv))

"""Record the second cut of the Langfuse video: why it matters, how Langfuse helps, where it helped, what it secures.

    python demo/langfuse/voice.py 2 && python demo/langfuse/record2.py [--shots] && python demo/langfuse/make2.py

The same local Langfuse UI and the same runs as record.py (nothing of Agnes runs again), told in a new order with new
cards. Uses record.py's Director and helpers; writes into demo/build/langfuse/v2/ so the first cut stays as it is.
The euro figures are the plan cost changes from Agnes's own replies to case ex-08: +9,638 with the flipped rule
(experiment 1), +997 with the right one (experiment 2).
"""
import asyncio
import importlib.util
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("lfrecord", HERE / "record.py")
rec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rec)

RUN1, RUN2 = rec.run_id("experiment.log"), rec.run_id("experiment2.log")  # read before BUILD moves to v2/
V2 = rec.BUILD / "v2"
rec.BUILD, rec.VOICE = V2, V2 / "voice"  # Director and voices() read these module globals at call time
PROJECT, STATE = rec.PROJECT, rec.STATE

PAD = {"s": 1.0, "g": 0.5}  # seconds of picture after the voice
GREY = 'style="font-size:{}px;font-weight:500;color:#8e8e96"'
BIG = 'style="font-size:{}px"'


def big(number, label, size=96):
    return f'<span {BIG.format(size)}>{number}</span><br><span {GREY.format(24)}>{label}</span>'


async def node(d, text, pause):
    """Click a node of the trace tree, scrolled into view first if the tree is long."""
    loc = d.page.get_by_text(text, exact=True).first
    await loc.scroll_into_view_if_needed()
    await d.hand.click(loc, pause)


async def park(d):
    d.hand.x, d.hand.y = 1180, 40  # where the pointer opens no hover card
    await d.page.mouse.move(d.hand.x, d.hand.y)


async def main(shots: bool):
    durations = rec.voices()
    # A little air after the voice where two cards share a scene, so each stays long enough to read without sound.
    for sid, extra in PAD.items():
        durations[sid] += extra
    trace = rec.ex08_trace_run1()
    print(f"run 1 {RUN1}, run 2 {RUN2}, ex-08 trace {trace}")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 810}, device_scale_factor=4 / 3,
                                            storage_state=str(STATE))
        for script in (rec.STAGE, rec.EVENTS, rec.FIND):
            await context.add_init_script(script)
        page = await context.new_page()
        d = rec.Director(page, durations, shots)
        trace_url = f"{PROJECT}/traces/{trace}"
        compare = f"{PROJECT}/experiments/results?baseline={RUN1}&c={RUN2}"
        # c1 (the app clip) is cut by make2.py from the existing app recording.

        # s: the stakes, with our own case
        await d.settle(trace_url)
        if "sign-in" in page.url:
            sys.exit("Not signed in: run demo/langfuse/peek.py once.")
        await park(d)
        await d.start("s")
        await asyncio.sleep(0.1)
        await d.card("Rules have big impact.<br>Mistakes are expensive.", hold=1.5, speed=12)
        await d.still("stakes")
        await d.card(big("11 of 13 weeks", "Brenkhof blocked by one flipped rule, instead of 2") + "<br>"
                     + big("+€9,638", "added to the plan, instead of +€997 with the right rule"), hold=0.3, speed=5)
        await d.still("numbers")
        await d.end()

        # n: the need
        await d.start("n")
        await d.card("No trust without transparency.", hold=0.2, speed=18)
        await d.still("card")
        await d.end()

        # g: what Langfuse shows: what Agnes read, the line behind the rule, dates to weeks, the solver, cost per call
        await d.start("g")
        await d.card("See how Agnes thinks —<br>and what she reads.", hold=1.2, speed=12)
        await page.evaluate("uncard()")
        await asyncio.sleep(0.4)
        await node(d, "read_attachment", 0.3)
        await page.evaluate("() => okMark(findText('is closed for maintenance'))")
        await asyncio.sleep(1.2)
        await d.still("read")
        await node(d, "weeks_for_dates", 0.2)
        await page.evaluate("() => okMark(findText('Weeks 4, 5 overlap'))")
        await asyncio.sleep(0.9)
        await d.still("weeks")
        await node(d, "cp-sat-solve", 0.9)
        await d.still("solve")
        # every step on a timeline, with its time and the cost of each model call
        await d.click("Timeline", pause=0.3)
        await d.zoom_text("Show labels", 1.7, 0.08, settle=1.5)
        await d.still("cost")
        await d.end()

        # k: where it helped: the answer and the saved rule disagree; the trace shows the step
        await d.wide(0.1)
        await d.settle(trace_url)
        await d.click("agnes-message", pause=0.3)
        await d.click("reply", pause=0.6)
        await park(d)
        await d.start("k")
        await asyncio.sleep(0.1)
        await page.evaluate("() => okMark(findText('I understood:', true))")
        await d.zoom_text("I understood:", 1.55, 0.35, last=True, settle=2.4)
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
            setTimeout(() => mark(el.parentElement), 700);
            return true; }""")
        if not ok:
            raise RuntimeError("complement row not found")
        await asyncio.sleep(1.6)
        await page.evaluate("""() => note('<span class=k>Said</span><span class=ok>weeks 4–5</span><br>'
            + '<span class=k>Saved</span><span class=bad>weeks 1–3, 6–13</span>')""")
        await asyncio.sleep(1.6)
        await d.still("said-saved")
        await page.evaluate("unnote()")
        await d.card("One prompt line fixed it.", hold=0.2, speed=16)
        await d.still("fix")
        await d.end()

        # e: what it secures: every change runs the whole dataset; the two runs side by side, then the numbers
        await d.wide(0.1)
        await d.settle(compare)
        await rec.collapse_filters(page)
        await park(d)
        await d.start("e")
        await d.card("We evaluate her autonomous work —<br>on every change.",
                     "All 17 cases as a Langfuse dataset, scored by the official checker", hold=1.8, speed=16)
        await d.still("card")
        await page.evaluate("uncard()")
        await asyncio.sleep(0.5)
        await page.evaluate("() => okMark(findText('+0.12'))")
        await d.zoom_text("+0.12", 1.25, 0.3, settle=2.6)
        await d.still("compare")
        await d.card(big("3 → 0", "closures read the wrong way round, in 60 runs each") + "<br>"
                     + big("0.87 → 0.99", "average case points, all 17 test cases"), hold=0.3, speed=6)
        await d.still("numbers")
        await d.end()

        # end card
        await d.start("end")
        await d.card("A transparent agent.<br>Trust you can check.", "Agnes × Langfuse", hold=0.3, speed=20)
        await d.still("end")
        await d.end(last=True)

        if not shots:
            (V2 / "scenes.json").write_text(json.dumps(d.scenes, indent=1))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main("--shots" in sys.argv))

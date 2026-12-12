"""Record the Langfuse video, version 4: a 20-second intro in the app's new look, then the story in Langfuse, told slowly.

    python demo/langfuse/voice.py 4 && python demo/langfuse/record4.py [--shots] && python demo/langfuse/make4.py

The intro is demo/langfuse/intro4.html (sky and horizon of the planner UI, two stills of the app as mockups). Then the
local Langfuse UI with the runs that already exist (nothing of Agnes runs again): the trace of case ex-08 (tree, email,
date tool, saved rule), the experiment with its two failed cases, the comparison after the fix.
The voice is one line per sentence (voice4.json) at its natural pace, with a pause between sentences and a longer one
where the camera moves to the next view, so every view stands still while it is talked about. Each beat waits for its
sentence. Uses record.py's Director and helpers; writes into demo/build/langfuse/v4/.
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
V4 = rec.BUILD / "v4"
rec.BUILD, rec.VOICE = V4, V4 / "voice"
rec.TAIL, rec.END = 0.4, 1.2
VOICE = rec.VOICE
GAP = 0.5  # pause between two sentences of one scene
AFTER = {"t1": 0.3, "t2": 0.8, "t3": 1.5, "t4": 0.2}  # longer pauses where the camera moves on
PAD = {"trace": 0.8, "exp": 1.0, "fix": 1.0}  # picture held after the voice, to read the last view without sound
SCENES = [("intro", ["i1", "i2", "i3", "i4"]), ("trace", ["t1", "t2", "t3", "t4", "t5"]), ("exp", ["e1"]),
          ("fix", ["f1"]), ("outro", ["end"])]
PROJECT, STATE = rec.PROJECT, rec.STATE
GREY = 'style="font-size:{}px;font-weight:500;color:#8e8e96"'


def seconds(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                capture_output=True, text=True).stdout)


def voices():
    """Each sentence at its own pace, only the silence before and after it cut and long breaths shortened; the sentences
    of a scene joined with their pauses. Returns scene lengths and where each sentence starts."""
    trim = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.03"
    pauses = "silenceremove=stop_periods=-1:stop_duration=0.55:stop_threshold=-40dB:stop_silence=0.45"
    clean = {}
    for part in json.loads((VOICE / "manifest.json").read_text()):
        src, out = VOICE / f"{part}.wav", VOICE / f"{part}.clean.wav"
        if not out.exists() or out.stat().st_mtime < max(src.stat().st_mtime, Path(__file__).stat().st_mtime):
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", f"{trim},areverse,{trim},areverse,{pauses}",
                            "-ar", "48000", "-ac", "2", str(out)], check=True)
        clean[part] = seconds(out)
    durations, starts = {}, {}
    for sid, parts in SCENES:
        out, at, inputs, graph = VOICE / f"{sid}.fast.wav", 0.0, [], ""  # .fast.wav: the name make.py's scene() reads
        for k, part in enumerate(parts):
            starts[part] = (at, clean[part])
            gap = GAP + AFTER.get(part, 0.0) if k < len(parts) - 1 else 0.0
            at += clean[part] + gap
            inputs += ["-i", str(VOICE / f"{part}.clean.wav")]
            graph += f"[{k}:a]apad=pad_dur={gap}[p{k}];"
        graph += "".join(f"[p{k}]" for k in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[a]"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-map", "[a]", "-ar", "48000",
                        "-ac", "2", str(out)], check=True)
        durations[sid] = seconds(out) + PAD.get(sid, 0.0)
    return durations, starts


class Director(rec.Director):
    starts: dict

    async def at(self, part: str, frac: float = 0.0):
        """Wait for a point in a sentence: its start, or a share of its length (above 1: into the pause after it)."""
        start, length = self.starts[part]
        wait = self.t0 + rec.LEAD + start + frac * length - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        elif wait < -0.25:
            print(f"  ! {part} {frac:.2f}: {-wait:.1f}s late")


async def park(d):
    d.hand.x, d.hand.y = 1180, 40  # where the pointer opens no hover card
    await d.page.mouse.move(d.hand.x, d.hand.y)


async def node(d, text, pause=0.3):
    """Click a node of the trace tree (the camera is wide: zoomed views are left with wide() and its full 1.2 s first)."""
    loc = d.page.get_by_text(text, exact=True).first
    await loc.scroll_into_view_if_needed()
    await d.hand.click(loc, pause)


async def main(shots: bool):
    durations, starts = voices()
    trace = rec.ex08_trace_run1()
    print(f"run 1 {RUN1}, run 2 {RUN2}, ex-08 trace {trace}; scenes {sum(durations.values()):.1f}s")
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

        # intro: what we build, in the app's look with two stills of it; then why every step has to be visible
        await page.goto((HERE / "intro4.html").as_uri())
        await page.evaluate("document.fonts.ready")
        await asyncio.sleep(1.0)
        d.hand.x, d.hand.y = 1500, 900  # pointer off the stage
        await d.start("intro")
        await d.at("i1", 0.0); await beat(1)
        await d.at("i2", 0.05); await beat(2)
        await d.still("rule")
        await d.at("i3", 0.0); await beat(3.1)
        await d.at("i3", 0.3); await beat(3.2)
        await d.at("i3", 0.6); await beat(3.3)
        await d.still("approve")
        await d.at("i4", 0.0); await beat(4)
        await d.at("i4", 0.48); await beat(4.1)
        await d.still("why")
        await d.end()

        # trace: one run of Agnes, step by step
        await d.settle(f"{PROJECT}/traces/{trace}")
        if "sign-in" in page.url:
            sys.exit("Not signed in: run demo/langfuse/peek.py once.")
        await park(d)
        await d.start("trace")
        await d.at("t1", 0.05)  # the tree: every step of the run
        await page.evaluate("() => { const el = findText('agnes-interpreter'); focusOn(el, 1.22, .08); }")
        await d.at("t1", 0.45)
        await d.still("tree")
        await d.at("t1", 0.9)
        await d.wide(1.25)
        await node(d, "read_attachment", 0.2)  # the email
        await page.evaluate("() => okMark(findText('is closed for maintenance'))")
        await d.zoom_text("is closed for maintenance", 1.5, 0.45, settle=1.2)
        await d.still("email")
        await d.at("t2", 1.0)
        await d.wide(1.25)
        await node(d, "weeks_for_dates", 0.2)  # the date tool: weeks 4 and 5
        await page.evaluate("() => okMark(findText('Weeks 4, 5 overlap'))")
        await d.zoom_text("Weeks 4, 5 overlap", 1.45, 0.4, settle=1.2)
        await d.still("weeks")
        await d.at("t3", 1.0)
        await d.wide(1.25)
        await node(d, "resolve", 0.2)  # the saved rule
        await d.click("Raw", pause=0.7)
        ok = await page.evaluate("""() => {
            const el = [...document.querySelectorAll('.json-view--property')].filter(e => e.textContent === 'complement'
              && e.getBoundingClientRect().height > 0).pop();
            if (!el) return false;
            el.scrollIntoView({block: 'center'});
            focusOn(el, 1.8, .42);
            setTimeout(() => mark(el.parentElement), 700);
            return true; }""")
        if not ok:
            raise RuntimeError("complement row not found")
        await asyncio.sleep(1.4)
        await d.still("saved")
        await d.at("t5", 0.3)
        await d.card('<span style="color:#8e8e96;font-weight:500">Said</span>&nbsp; <span style="color:#1f8a4c">weeks 4–5</span><br>'
                     '<span style="color:#8e8e96;font-weight:500">Saved</span>&nbsp; <span style="color:#d92d20">every week except 4–5</span>',
                     "The answer read right. The saved rule did the opposite.", hold=0.2, speed=14)
        await d.still("said-saved")
        await d.end()

        # exp: the dataset run of all 17 cases; filtered to the cases that failed
        await d.settle(f"{PROJECT}/experiments/results?baseline={RUN1}")
        await rec.no_auto_compare(page)
        await rec.collapse_filters(page)
        await park(d)
        await d.start("exp")
        await d.at("e1", 0.3)
        await d.hand.click(page.locator("[contenteditable]").first, 0.2)
        await page.keyboard.type("scores.turns_passed:<1", delay=28)
        await page.keyboard.press("Enter")
        await asyncio.sleep(0.4)
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.8)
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

        # fix: the two runs side by side, already zoomed when the scene starts; then the numbers
        await d.settle(f"{PROJECT}/experiments/results?baseline={RUN1}&c={RUN2}")
        await rec.collapse_filters(page)
        await park(d)
        await page.evaluate("() => { okMark(findText('+0.12')); okMark(findText('+0.08')); focusOn(findText('+0.12'), 1.3, .3); }")
        await asyncio.sleep(1.4)
        await d.start("fix")
        await d.still("compare")
        await d.at("f1", 0.38)
        await d.card('<span style="font-size:30px;font-weight:500;color:#8e8e96">One prompt line</span><br>'
                     '<span style="font-size:92px">3 of 60 → 0 of 60</span><br>'
                     f'<span {GREY.format(24)}>closures read the wrong way round, before → after</span><br>'
                     '<span style="font-size:92px">0.88 → 0.99</span><br>'
                     f'<span {GREY.format(24)}>official test score, all 17 cases</span>', hold=0.2, speed=8)
        await d.still("numbers")
        await d.end()

        # outro: calm end card
        await d.start("outro")
        await d.card("Agnes × Langfuse", "Spherecast challenge &nbsp;·&nbsp; CSEE × OpenAI Hackathon Munich 2026", hold=0.2, speed=24)
        await d.still("end")
        await d.end(last=True)

        if not shots:
            (V4 / "scenes.json").write_text(json.dumps(d.scenes, indent=1))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main("--shots" in sys.argv))

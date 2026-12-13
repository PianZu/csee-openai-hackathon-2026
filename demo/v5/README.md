# Video 5: Agnes, the layer in between (3 minutes)

Output: `demo/out/v5-agnes-layer.mp4` and `.srt`. Story: the problem (the solver does not know the rules), Agnes as the
layer between the planner's words and the solver's numbers, the app demo (PDF rule, a question, a decline, a habit from
the planner log), trust and result.

| File | What it does |
|---|---|
| `voice.json` | The spoken text, one entry per beat |
| `voice.py` | Voice clips and word times (ElevenLabs through Atlas Cloud, `ATLASCLOUD_API_KEY` in `.env`) |
| `pitch.html` | The slides (part A: problem and the layer, part C: trust, result, end) |
| `record.py` | Records the slides in the narrator's time |
| `serve.sh` | Starts the service for the recording (port 8013, longer solver limits, a copy of the database) |
| `record_app.py` | Drives the real app like a planner and records it, one mark per spoken beat |
| `replay.py` | `capture`: a proxy that writes down the service's answers once. `serve`: plays them back, so a recording takes 3 minutes |
| `make.py` | Cuts slides, app and voice together, with music and subtitles |

## Fast: a new look of the UI (about 3 minutes)

The page comes live from `app/web`, only the service's answers are played back from `demo/v5/replay.jsonl`
(a real run, nothing made up). Agnes' working time runs as a time-lapse.

```bash
python demo/v5/replay.py serve --port 8015                  # terminal 1
python demo/v5/record_app.py --url http://localhost:8015    # terminal 2, about 3 minutes
.venv/bin/python demo/v5/make.py
```

When the service changes (new data, new steps) or the story changes, capture once more (about 5 minutes with Docker
closed): `demo/v5/serve.sh`, then `python demo/v5/replay.py capture` (proxy on :8014), then
`python demo/v5/record_app.py --url http://localhost:8014`.


## The story of Bart (current video: demo/out/v5-bart.mp4)

1. `.venv/bin/python demo/v5/voice.py`: the narrator (ElevenLabs "George") for every line in `voice.json`
2. `.venv/bin/python demo/v5/hook.py`: the team's film `demo/raw/Mein Film.mp4`, recut, with narrator, error sounds,
   vine boom, choir (`demo/v5/sfx`); the phone clips go to `demo/build/v5/broll`
3. `python demo/v5/record.py`: the slides in `story.html` (how we built it, 17/17, end card)
4. the app demo: `app.mp4` from `record_app.py`, live or through `replay.py serve`
5. `.venv/bin/python demo/v5/make.py`: everything cut together, Chopin (`demo/raw`) under the hook and quietly after

## Version 3 (demo/out/v5-bart-v3.mp4, 2:51)

Version 2 on the new UI (side bar, habits panel) with both bonus tracks: after the habits from the planner log
(track A), Agnes assesses the news (track B), says why the drought in Thailand is a risk for the plan, drafts the
inquiries (never sent), reads Lotavana's reply and proposes its limit of 3,000 units, which Bart approves. Narrator
lines d11 and d12. The app was recorded live through `replay.py capture` (sidebar collapsed), so `replay.jsonl` now holds tracks A and B; the old one is `replay-v2.jsonl`; version 2's recording is kept as
`demo/build/v5/app-v2.mp4` (copy it back to `app.mp4` to cut version 2 again).

```bash
demo/v5/serve.sh &                                                  # wait for "Application startup complete"
python demo/v5/record_app.py --url http://localhost:8013           # about 20 minutes: Agnes really solves
.venv/bin/python demo/v5/voice.py                                  # only if voice.json changed
PW_PYTHON=python .venv/bin/python demo/v5/make_v3.py
```

## Version 2 (demo/out/v5-bart-v2-final.mp4, 2:29; the first cut stays)

The hook (0:00-0:25, ending on the finger pressing send) is version 1's `hook.mp4`, unchanged; Chopin under it until the
angel choir. Then: the app sharp at a true 16:9, calm 1.15x push-ins, no "is live" toast; Fred again quietly from the
demo on (its drop lands on Agnes' first answer, about 0:40); how we built it as one line Agnes travels along
(`story2.html`), no 17/17 slide; Bart happy, then a close-up in slow motion, warm light out of his laptop and
`demo/raw/peak-writing.png` (mirrored, so the faces line up) fading in, with Shock The World. Captions like Apple's
accessibility captions (`captions.py`: short phrases, figures for numbers, white on transparent black).

```bash
.venv/bin/python demo/v5/replay.py serve --port 8015 &             # or demo/v5/serve.sh for a live run
python demo/v5/record_app.py --url http://localhost:8015           # app.mp4
.venv/bin/python demo/v5/hook.py                                   # hook.mp4 (version 1's hook)
python demo/v5/record.py --v2                                      # arch2.mp4, end2.mp4 from story2.html
PW_PYTHON=python .venv/bin/python demo/v5/make_v2.py               # PW_PYTHON: a Python with playwright, for the captions
```

(`hook.py --v2` is an earlier try, a hook without the finger; `make_v2.py` no longer uses it.)

## Slow: everything live (for example after the UI changes)

Needs Python with `playwright` (it uses the installed Chrome, no browser download).

```bash
demo/v5/serve.sh                                         # terminal 1, wait for "Application startup complete"
python demo/v5/record_app.py --url http://localhost:8013 # terminal 2, about 20 minutes: Agnes really solves
python demo/v5/record.py                                 # only if the slides or the voice changed
.venv/bin/python demo/v5/make.py                         # about 2 minutes
```

## Things we learned

- **Distorted UI:** headless Chrome films its window, not the page: about 87 px of the height went to an invisible
  toolbar, so a 1280 x 720 page came out 1280 x 633 and was stretched to 16:9. `Screencast.start` (`demo/record.py`)
  now sizes the window until the screencast sees exactly the page. The app is filmed at 1920 x 1080 with the page
  zoomed 1.5x (lays out like 1280 x 720, but sharp); `record_app.py` gives back the `vh` sizes the zoom would grow.

- **Solver limits:** with the default limits the PDF rule ran into the time limit while Chrome was recording.
  `serve.sh` sets `SOLVER_TIME=120 SOLVE_TIME=180 SOLVER_MAX_SECONDS=420 BASIC_SOLVER_TIME=120 SOLVER_WORKERS=6`.
  Waiting is shown as a time-lapse, so longer solves cost nothing in the video.
- **No glass blur in the recording:** headless Chrome redraws `backdrop-filter` very slowly (about 250 ms per mouse
  move), so `record_app.py` turns it off. Everything else is the real UI.
- **Clock drift:** Chrome's frame times ran about 6 % fast against the system clock. `record_app.py` stretches its
  marks onto the video's timeline (`scale` in `app.marks.json`).
- **The voice must match what Agnes says.** The model's reply can differ between runs (in the last run the Thailand
  rule gave a question about the 20-day rule, not about the missing country). After a new recording, read the replies
  (`GET /ui/state`) and the cost numbers, adjust `voice.json` (`d3`, `d6`, `d7`), run `voice.py`, then `make.py`.
- Close Docker Desktop while recording: with it running, one solve took 7 minutes instead of 1.
- Numbers of the capture in `replay.jsonl`: PDF rule +€11,862; earlier live run: PDF rule +€12,037 (6 pantry products), Thailand proposal +€37,421 (2 data fixes,
  2 stock rules), 90 days declined (Hamburg week 4 needs 96,264 units, holds 86,000), Mekoralis habit +€5,699.

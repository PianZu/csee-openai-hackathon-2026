# Marble — Task Autocomplete for Knowledge Work (Summary)

Condensed briefing for humans and AI agents. Sources: `challenge.md`, `Marble x Make it Exist.pdf`. The raw files remain the source of truth.

## Goal in one sentence

Build a computer-use agent that notices a repetitive task while the user is doing it, learns how to do it from traces of past runs, and finishes it on screen, while the user can steer it or wave it off without leaving their app or browser tab.

## About Marble (context)

- Marble records how work actually gets done in a company (desktop client, UI-level traces), turns it into a process ontology (teams → clusters → workflows → variants), ranks workflows for automation, and deploys "AI coworkers" on them with humans in the loop.
- Core belief: agents are limited less by what they *can* do than by what they *know* about the task. Traces are that knowledge.

## What "intuitive" means to Marble (design principles)

1. **Notice** — spot the right moment to take work off your plate; stay quiet otherwise.
2. **Recall** — learn how the job is done from sample traces.
3. **Ask** — ask before an uncertain step instead of guessing.
4. **Finish** — complete the job on screen and hand control back.

## What to build

- Pick a task people repeat.
- Use traces of past runs to teach the agent to do it on screen (real computer use, not just an API call).
- Free choice of interface: a shortcut, a quiet nudge, or something new.
- The user must be able to steer or dismiss it in place.

## What you get

- Starter repo: https://github.com/marble-company/make-it-hackathon
  - Sample data for **two workflows: invoice follow-up and purchase routing**: recordings, click traces, workflow maps.
  - Starter: **OpenAI Agents SDK + Cua**. "Try the CLI" in the README; the default run replays a purchase request on a disposable desktop.
- Public datasets on SOPs, browser use, computer use and knowledge work.

## Judging: timing, trust, depth, fit

| Criterion | Question |
|---|---|
| Timing | Does it help at the right moment and stay quiet otherwise? |
| Trust | Does it ask instead of surprising? |
| Depth | Is it real computer use? |
| Fit | Does it fit into someone's day? |

No weights are given.

## Submission

- Demo video
- Code with a README
- Short pitch deck

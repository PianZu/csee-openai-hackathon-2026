# Reonic — Site Visit Copilot (Summary)

Condensed briefing for humans and AI agents. Sources: `challenge.md`, `Reonic_CSEE_OpenAI_2026_Site_Visit_Copilot_OnePager.pdf`, `Reonic CSEE x OpenAI Hackathon 2026 final 1.pdf`. The raw files remain the source of truth; details on the checklist format and domain live in the challenge's `CONTEXT.md` (provided with the challenge materials, not in this repo).

## Goal in one sentence

Turn unsorted site-visit photos plus a meeting transcript or voice note into a filled-out Reonic installer checklist, with evidence for every answer and flags for what is missing, contradictory or easy to overlook.

## About Reonic (context)

- "The AI operating system for installers" of solar PV, battery storage, heat pumps and wallboxes: CRM, quotes, 3D planning, installation management, invoicing, plus AI agents (WhatsApp assistant, lead scoring, project summaries, voice notes).
- ~4,000 installer companies, 10k+ users, $2B+ project revenue per year.
- Product principle from the deck: understand the customer inside out, make it as easy as possible, **be voice-based**.

## The checklist

The form an installer fills out after a home visit; planners design the system from it. Sections include: customer wishes, building and scaffolding, roof, meter cabinet, heating, possible heat pump location, data for the grid operator.

## Inputs → Copilot → Outputs

| In | Copilot | Out |
|---|---|---|
| Unsorted site visit photos | Sort photos into checklist upload slots | Filled checklist: selected options, written answers, photos in the right slots |
| Meeting transcript or voice note | Extract facts from the conversation | Evidence per answer (which photo / transcript passage) |
| The checklist to fill | Cross-check photo vs. transcript | Flags: **missing**, **conflict**, **overlooked** |

The deck explicitly asks for **vision, speech and reasoning in separate steps, not one giant prompt**.

## Why it's hard (and what the jury will probe)

- **Messy evidence:** dark basements, odd angles, fingers in the frame, small talk, unnamed speakers.
- **Flag, don't invent:** e.g. main fuse behind a closed cover → flag the gap, don't guess.
- **Two sources that disagree:** homeowner says "a small heater under the sink", the photo shows a tank → make the conflict visible.
- Typical things that slip through: outdated meter cabinet, asbestos roof, a photo nobody took.

## Minimum requirements

1. Fill the example checklist from photos + a transcript, with evidence. **Signatures stay empty.**
2. Flag missing photos/info, contradictions and overlooked issues.
3. User can correct a field or add a photo → checklist updates.

## Stretch goals

- Photo quality check: blur, reflections, obstructed view, fingers.
- On-site voice notes with speech-to-text.
- More sources such as emails.
- Ask the homeowner for missing information.

## What you get

- `checklist.types.ts` + an example checklist (JSON)
- 3 anonymized meeting transcripts, ~30 min each
- AI-generated site visit photos
- `CONTEXT.md`: checklist documentation, transcripts, domain tips
- All in English. **No real personal data (GDPR):** generate your own test cases.

## 5-minute demo

1. **A visit happens:** photos + transcript/voice note go in.
2. **The checklist fills itself:** answers with evidence, photos in the right slots.
3. **Gaps and conflicts:** flagged, fixed by the user, checklist updates.
4. **How you know it works:** own test cases, edge cases, known failures (e.g. blurry photo → flagged).

## Judging

- **Technical depth:** a real pipeline, not one giant prompt, and your tests.
- **User fit:** a workflow that makes sense for installers; users see the evidence, correct it and trust it.
- **Business impact:** time saved per visit, fewer second visits and surprises.
- **Execution & demo:** works end to end, results are visibly right.

No weights are given.

## Submission and timing

- Working demo (video), code with README, short pitch deck.
- Kickoff Fri 11 Dec 2026, 14:00. The deck names **Sat 12 Dec, 23:59** as the submission deadline; the one-pager gives "Fri 11 Dec to Sun 13 Dec" as the overall timing. Track winner is picked on Sunday with the jury. Confirm the deadline on site.
- Questions: ask Reonic on site, otherwise via the organizer's platform.

# Reonic: Site Visit Copilot

> Turn site visit photos and conversations into a completed installer checklist—with evidence for every answer.

After visiting a home, installers document everything planners need to design a solar, battery or heat pump system: customer wishes, roof conditions, the meter cabinet, heating and more.

Filling out this checklist by hand takes time, and important details can slip through. Build an AI copilot that does the paperwork and spots what needs another look.

## What to build

Create a copilot that takes:

- Unsorted photos from a home visit.
- A meeting transcript or voice note.
- The checklist to complete.

It should interpret the photos and conversation, cross-check both sources and produce:

- **A filled checklist:** selected options, written answers and photos in the correct upload slots.
- **Evidence for every answer:** show where the information came from.
- **Clear flags:** identify missing information, conflicting evidence and easily overlooked issues.

Flag gaps instead of inventing answers. If the homeowner's statement conflicts with a photo, make that visible.

## Minimum requirements

- Complete the example checklist from photos and a transcript, with supporting evidence. Leave signatures empty.
- Flag missing photos or information, contradictions and overlooked issues.
- Let users correct a field or add a photo, then update the checklist accordingly.

## Stretch goals

- Detect poor photo quality, such as blur, reflections or obstructed views.
- Support on-site voice notes with speech-to-text.
- Incorporate additional sources, such as emails.
- Ask the homeowner for missing information.

## What you get

- `checklist.types.ts` and an example checklist in JSON.
- Three anonymized meeting transcripts, approximately 30 minutes each.
- AI-generated site visit photos.
- Checklist documentation, transcripts and domain tips in `CONTEXT.md`.

Materials are in English. Use no real personal data; generate your own test cases.

## Your demo and submission

In a five-minute demo, show:

1. **A visit happens:** upload photos and a transcript or voice note.
2. **The checklist fills itself:** answers include evidence, and photos appear in the correct slots.
3. **Gaps and conflicts get resolved:** users correct information, and the checklist updates.
4. **How you know it works:** demonstrate your tests, edge cases and failures.

Submit a working demo, code with a README, and a short pitch deck.

## How we judge

- **Technical depth:** a thought-through pipeline beyond one giant prompt, supported by testing.
- **User fit:** a workflow that makes sense for installers.
- **Business impact:** clear value for the installation and planning process.
- **Execution and demo:** working results that are visibly correct.

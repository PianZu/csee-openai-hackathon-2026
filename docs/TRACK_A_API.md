# Bonus track A: planner-log findings

Agnes reads the planner log (`bonus/a_planner_changes/suggestion_log.csv`), finds recurring planner adjustments and offers them with evidence in the planner-log panel at `/`. [Demo reference](DEMO.md#3-bonus-track-a-rules-nobody-wrote-down)

**Propose** creates an ordinary proposal. In the browser, **Approve** sends the pending `run_id` to `POST /ui/approve`. Direct API callers can use `POST /approve`.

## The calls

| Call | What it does | Typical time |
|---|---|---|
| `GET /discoveries` | All findings with evidence, open question and status, plus the one-offs | instant |
| `POST /discoveries/{id}/propose` | Turns a finding into a normal Agnes proposal. Optional body `{"weeks": [7, 8]}` | 30 s to 2.5 min (same solver as a chat message) |
| `POST /discoveries/{id}/reject` | Marks the finding as rejected | instant |
| `POST /approve` | Existing call: activates the open proposal, whether it came from the chat or from a finding | instant |

An unknown `id` gives HTTP 404. `/reset` sets all findings back to `new`.

## `GET /discoveries`

```json
{
  "available": true,
  "rows": 635,
  "changed_or_rejected": 171,
  "explained": 126,
  "discoveries": [ { ...finding... } ],
  "one_offs": [ { ...one-off... } ]
}
```

`available` is `false` (and both lists are empty) when the service has no planner log.
`explained` of `changed_or_rejected` is a good headline: "126 of 171 planner changes follow 4 habits".

### One finding (real output, shortened)

```json
{
  "id": "pause-wiszelka-partners-02-16",
  "pattern": "pause",
  "title": "Wiszelka Partners: no orders in mid-February",
  "rule": { "kind": "order_limit", "description": "Place no orders with Wiszelka Partners in week 7 (recurring break seen in the log).", "...": "..." },
  "evidence": {
    "support": 9,
    "against": 0,
    "share": 1.0,
    "years": [2025, 2026],
    "support_rows": [69, 70, 370, "..."],
    "against_rows": [],
    "comments": {"winter break at the supplier": 4, "no shipments these weeks": 1},
    "summary": "All 9 suggestions of Wiszelka Partners for the order weeks starting 17 Feb 2025, 16 Feb 2026 were rejected, in 2 different years. 0 orders of Wiszelka Partners were placed in these weeks of the year. Planner comments: 'winter break at the supplier' (4), 'no shipments these weeks' (1). Seen from 17 Feb 2025 to 16 Feb 2026.",
    "first_seen": "2025-02-17",
    "last_seen": "2026-02-16",
    "stopped": false
  },
  "affects_plan": true,
  "plan_weeks": [7],
  "question": "Between 26 Jan and 09 Mar the log has no order of Wiszelka Partners, so the break may be longer than the weeks seen. The log proves the break for week 7 only. Should I block week 7 only, or more of weeks 5 to 9?",
  "status": "new"
}
```

| Field | Use in the UI |
|---|---|
| `id` | For the propose and reject calls. Stable for the same log |
| `title` | Card title |
| `evidence.support` / `evidence.against` | The main number: "9 for, 0 against" |
| `evidence.summary` | The evidence sentence, shown on the card |
| `evidence.comments` | Optional: the planner comments as small tags |
| `evidence.support_rows` | Optional: row ids in the log, for a "show rows" detail |
| `evidence.first_seen` / `evidence.last_seen` | ISO dates of the earliest and latest row that follows the habit. Shown as "Seen 2025-02-17 – 2026-02-16" |
| `evidence.stopped` | `true` when the habit's scope has rows in a later year than `last_seen` and none of them follow it: the planner had the chance and did not apply it (see below). Show a "stopped" badge; "Propose" is declined |
| `affects_plan` | `false` means the habit lies outside the plan weeks 1 to 13: show it greyed with `note`; "Propose" is declined |
| `plan_weeks` | The plan weeks the rule touches |
| `note` | Only present when there is something to say, e.g. "outside the plan" |
| `question` | Only present when the log cannot settle something. For a `pause`, show a week picker (see below) |
| `status` | `new`, `proposed` (open proposal waiting for Approve), `active` (approved rule), `rejected` |
| `rule` | The rule entry as stored. The UI does not need it |

**When a habit counts as stopped.** The scope of a finding is its own rows: the rows that follow
the habit (`support_rows`) and the rows of the same supplier, period or category that do not
(`against_rows`). `stopped` is `true` when the newest year among these rows is later than the year of
`last_seen`, so in that year the planner did not follow the habit even once. Only the finding's own
rows count, not the end of the whole log: a break in August is not stopped because the log ends in
May. A finding with no `against_rows` is never stopped. A stopped finding stays in the list with its
evidence, but `propose` declines it with the reason "last seen <date>; not applied since". None of
the four findings of the real log is stopped.

The four findings of the real log:

| id | Title | For / against | `affects_plan` |
|---|---|---|---|
| `rounding-mekoralis-trading-500` | Mekoralis Trading: order only in multiples of 500 | 90 / 0 | true |
| `pause-wiszelka-partners-02-16` | Wiszelka Partners: no orders in mid-February | 9 / 0 | true |
| `seasonal-drinks-up-05-07` | Drinks: orders raised by about 16% in May to July | 30 / 0 | false |
| `pause-castorella-alimentos-08-10` | Castorella Alimentos: no orders in August | 5 / 0 | false |

### One one-off

```json
{
  "label": "truck was full",
  "rows": [6, 9, 40, 66, 332, 361, 478, 505, 510],
  "reason": "9 rows (6 raised, 3 cut) spread over 4 supplier(s), 7 product(s) and 3 years; no detector finds a common supplier, period or amount in them: no rule."
}
```

Good for a small "not a rule" section: it shows that Agnes does not turn every change into a rule.

## `POST /discoveries/{id}/propose`

No body, or `{"weeks": [7, 8]}` for a finding with `pattern: "pause"` (the planner answers the open question).
The reply has the same shape as `POST /message`, plus the finding id:

```json
{
  "type": "proposal",
  "finding": "rounding-mekoralis-trading-500",
  "text": "I found this habit in the planner log: Mekoralis Trading: order only in multiples of 500.\nEvidence: 90 of 90 order lines of Mekoralis Trading end on a multiple of 500. ...\nI understood the following. Approve to activate it.\nNew rule R1: Order from Mekoralis Trading only in multiples of 500 units. (line_multiple; multiple 500)\nTotal cost: 265,808 euros -> 269,176 euros (+3,368 euros).\n..."
}
```

- `type: "proposal"`: show it like a chat proposal, with the Approve button. Nothing is active yet.
- `type: "question"` / `"data_gap"`: show it like a chat question; the planner can answer in the chat.
- `type: "decline"`: e.g. a finding outside the plan, a stopped habit, or one that is already active.

Real examples of the short replies:

```json
{"type": "decline", "text": "I found this habit in the planner log: Drinks: orders raised by about 16% in May to July. May to July is outside the plan (weeks 1 to 13, 04 Jan to 04 Apr 2027), so it changes nothing in the current plan. I keep it in the list of findings, but I do not add a rule that changes nothing."}
{"type": "question", "text": "Only the weeks of a break can be set. Please propose this finding without weeks."}
```

A propose call replaces an open proposal or question, like a new chat message does.

## `POST /discoveries/{id}/reject`

```json
{"type": "rejected", "text": "I will not propose 'Castorella Alimentos: no orders in August' again. No rule was changed."}
```

Rejecting a finding that has an open proposal drops that proposal. A finding that is already `active` cannot be
rejected here (reply `decline`); the planner removes the rule in the chat instead ("remove rule R1").

## Suggested panel

1. Headline: "Agnes found 4 habits in 2 years of planner changes (126 of 171 changes explained)".
2. One card per finding: title, "9 for, 0 against", the evidence sentence, status badge.
   - `affects_plan: false`: greyed, with `note`.
   - `question` on a `pause`: the question text and week checkboxes. The weeks in `plan_weeks` are ticked; offer
     the weeks the question names (for Wiszelka 5 to 9). Send the ticked weeks with "Propose".
3. Buttons "Propose" and "Reject" on cards with status `new` or `rejected`. Show a spinner while propose runs.
4. The proposal appears where chat proposals appear, with the usual Approve button.
5. Reload `GET /discoveries` after every propose, reject, approve and reset, so the badges stay right.
6. A collapsed "Not rules" section with the one-offs.

Demo tips (measured in the Docker container with the final-test limits):

- **Mekoralis shows the effect on the plan.** Propose → approve: all Mekoralis lines become multiples of 500,
  cost about +2,300 euros (+0.9 %).
- **Wiszelka shows the honest question, not a cost.** The log proves the break only for week 7 and asks about
  weeks 5 to 9. Week 7 alone changes nothing (the basic plan orders nothing from Wiszelka in week 7). Weeks 7 and 8
  remove the Wiszelka orders of week 8, but the solver moves them to other weeks, so the cost changes by only a few
  euros (+6 euros after the Mekoralis rule). Show the question and the week picker; do not promise a visible
  cost change.

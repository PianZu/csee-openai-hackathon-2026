# Bonus track B: API calls

Reference for the Track B API. Agnes reads six news items, says which are a risk for the purchase plan and why, drafts
inquiries to the suppliers who could help, reads the suppliers' prepared replies and proposes each constraint in
them as its own rule. The material is in `bonus/b_external_signal/`. The code is in
`app/signals/`. Background: [`DEMO.md`](DEMO.md) section 4.

**The two rules for any client:**

1. Reading news and replies changes nothing: no rule, no plan, no open proposal. Drafts are **never sent**; there is
   no send call and the data has no e-mail addresses.
2. A constraint from a reply is never active by itself. "Propose" creates an ordinary proposal; it becomes active
   when the planner presses the existing **Approve** button (`POST /approve`). One constraint at a time.

## The calls

| Call | What it does | Typical time |
|---|---|---|
| `GET /signals/news` | The six news items; with judgement and drafts once assessed | instant |
| `POST /signals/news/{id}/assess` | Judges one news item (one model call) and drafts the inquiries | 5 to 30 s, then cached |
| `GET /signals/replies` | The six supplier replies; with their constraints once read | instant |
| `POST /signals/replies/{id}/read` | Finds the constraints in one reply (one model call) | 10 to 60 s, then cached |
| `POST /signals/candidates/{id}/propose` | Turns one constraint into a normal Agnes proposal | 30 s to 2.5 min (same solver as a chat message) |
| `POST /signals/candidates/{id}/reject` | Marks a constraint as rejected | instant |
| `POST /approve` | Existing call: activates the open proposal, wherever it came from | instant |

An unknown id gives HTTP 404; so does a candidate whose reply was not read yet. The model answers are cached on
disk, so a second assess or read of the same item is instant and gives the same result. `/reset` clears the
rules, the open proposal and the rejected marks; judgements and readings stay (they do not depend on the rules).
Without `OPENAI_API_KEY`, assess and read reply with `{"type": "question", "text": "...the language model did not answer..."}`.

## Step 1: news

`GET /signals/news` lists the items, the assessed ones first (`affects_plan`, then `watch`, then `not_relevant`).
`POST /signals/news/{id}/assess` returns one item in the same shape.

### One assessed item (real output, shortened)

```json
{
  "id": "2027-01-05_thai_coconut_harvest",
  "title": "Drought cuts Thai coconut harvest by a third",
  "source": "Asia Agri Wire, 5 January 2027",
  "text": "BANGKOK. The coconut harvest in the main growing provinces of Thailand is about ...",
  "assessed": true,
  "assessment": {
    "relevance": "affects_plan",
    "model_relevance": "affects_plan",
    "reason": "Thai exporters plan to ration deliveries in the first quarter of 2027, putting January–March orders for Coconut Chips 100 g, Coconut Water 500 ml and Coconut Milk 400 ml from Lotavana Foods at risk. ...",
    "products": [{"id": 1, "name": "Coconut Chips 100 g", "how": "model"}, "..."],
    "suppliers": [{"id": 1, "name": "Lotavana Foods", "how": "model"}],
    "alternatives": [{"id": 2, "name": "Brenkhof Produktion", "how": "model"}, "..."],
    "lanes": ["Lotavana Foods -> Coconut Chips 100 g", "Brenkhof Produktion -> Coconut Milk 400 ml", "..."],
    "effects": ["less_quantity", "higher_price"],
    "from_date": "2027-01-01",
    "to_date": "2027-03-31",
    "quote": "Several large exporters of coconut water, coconut milk and coconut snacks told their customers that they will ration deliveries in the first quarter.",
    "quote_found": true,
    "matches": {"products": ["..."], "countries": [{"id": 1, "name": "Lotavana Foods", "how": "supplier in Thailand"}, "..."], "years": [2027]},
    "notes": []
  },
  "drafts": [
    {
      "id": "2027-01-05_thai_coconut_harvest--1",
      "supplier": "Lotavana Foods",
      "role": "hit",
      "products": ["Coconut Chips 100 g", "Coconut Water 500 ml", "Coconut Milk 400 ml"],
      "subject": "Your deliveries of Coconut Chips 100 g, Coconut Water 500 ml and Coconut Milk 400 ml until 04 April 2027",
      "text": "Dear Lotavana Foods team,\n\nwe read the news \"Drought cuts Thai coconut harvest by a third\" ...",
      "status": "draft"
    }
  ]
}
```

| Field | Use in the UI |
|---|---|
| `assessment.relevance` | The badge: `affects_plan` (red, "risk for the plan"), `watch` (amber), `not_relevant` (grey) |
| `assessment.model_relevance` | Differs from `relevance` when code corrected the model; then `notes` says why. Worth showing: "Agnes checked the dates" |
| `assessment.reason` | The warning text for the planner |
| `assessment.suppliers` / `alternatives` | "Hit" and "may help" supplier chips |
| `assessment.quote` | The key sentence of the item; highlight it in `text` |
| `assessment.notes` | What code corrected or could not confirm, e.g. dates after the plan |
| `assessment.matches` | What code found in the text before the model judged it. Optional detail |
| `drafts` | The inquiry drafts. Empty for items that are not relevant |
| `drafts[].role` | `hit` (the news hits it), `current` (sells us the product), `new_source` (could offer it), `hit_check` (asked whether it is affected) |
| `drafts[].text` | Plain text with line breaks; show it in a read-only mail view |

Drafts are built from the **current** plan (the planned quantities in the text), so they change after an approve.

The six items with the real model:

| id | `relevance` | Drafts |
|---|---|---|
| `2027-01-05_thai_coconut_harvest` | `affects_plan` | 6: Lotavana (hit), Brenkhof, Mekoralis, Castorella (current), Siamelle, Wiszelka (new source) |
| `2027-01-06_spanish_olive_oil` | `watch` (model said `affects_plan`; code: prices rise from 1 April, the last order week starts 29 March) | 1: Castorella (hit_check) |
| `2027-01-05_packaging_regulation` | `watch` (from 2030) | 0 |
| `2027-01-08_vendimora_app` | `watch` (Vendimora is our customer; the app changes no purchase) | 0 |
| `2027-01-04_cocoa_record` | `not_relevant` | 0 |
| `2027-01-07_retail_sales` | `not_relevant` | 0 |

## Step 2: replies

"Instead of waiting for an answer" the planner opens the prepared reply. `GET /signals/replies` lists the six
replies (`read: false` until read). `POST /signals/replies/{id}/read` returns one reply with its candidates.

### One read reply (real output, shortened)

```json
{
  "id": "reply_lotavana_foods",
  "from": "Niran Chaiyasit <niran@lotavana.example>",
  "subject": "RE: Coconut products in the first quarter",
  "text": "Dear planning team,\n\nthank you for your message. ...",
  "read": true,
  "supplier": "Lotavana Foods",
  "summary": "Lotavana Foods caps orders for the three coconut products at 3,000 units combined through March 31, 2027, raises their prices by 6% for orders placed from February 1, and leaves other products unchanged.",
  "useful": true,
  "candidates": [
    {
      "id": "reply_lotavana_foods--2",
      "statement": "constraint",
      "description": "Order no more than 3,000 units combined of Coconut Chips 100 g, Coconut Water 500 ml, and Coconut Milk 400 ml from Lotavana Foods through March 31, 2027.",
      "quote": "... we can accept orders for at most 3,000 units of coconut products in total until the end of March. ...",
      "quote_found": true,
      "rules": [{"kind": "sum_limit", "...": "..."}],
      "question": "",
      "notes": [],
      "status": "new"
    },
    {
      "id": "reply_lotavana_foods--5",
      "statement": "no_change",
      "description": "All other Lotavana Foods products remain available as usual.",
      "quote": "All other products are not affected. Jasmine rice, curry paste and the fruit chips are available as usual.",
      "rules": [],
      "status": "nothing_to_do"
    }
  ]
}
```

| Field | Use in the UI |
|---|---|
| `summary` | One line under the reply |
| `useful` | `false` when the reply has no constraint and no open question (Siamelle): show "Nothing useful in this reply" |
| `candidates[].statement` | `constraint` (a rule), `unclear` (Agnes asks), `no_change`, `not_relevant` |
| `candidates[].quote` | Highlight it in the reply text, so the planner sees where the rule comes from |
| `candidates[].question` | For `unclear`: the question to the planner |
| `candidates[].notes` | What code changed or refused (e.g. a rule for another supplier) |
| `candidates[].status` | `new`, `proposed`, `active`, `rejected` for constraints; `question` for unclear ones; `nothing_to_do` otherwise |
| `candidates[].rules` | The rule entries as they will be stored. The UI does not need them |

## Step 3: propose one constraint

`POST /signals/candidates/{id}/propose`, no body. The reply has the same shape as `POST /message`, plus the
candidate id, and starts with the supplier's own words:

```json
{
  "type": "proposal",
  "candidate": "reply_wiszelka_partners--4",
  "text": "Wiszelka Partners replied: \"Our winter break is from 15 to 28 February. We accept no orders in these two weeks.\"\nI understood the following. Approve to activate it.\nNew rule R1: Block all orders to Wiszelka Partners from 15 through 28 February 2027. (order_limit; max_units 0)\nTotal cost: 265,766 euros -> 266,281 euros (+515 euros).\n..."
}
```

- `type: "proposal"`: show it like a chat proposal, with the Approve button. Nothing is active yet.
- `type: "question"`: an `unclear` statement (Mekoralis: "closed for Tet in the first half of February"). The
  planner answers in the normal chat ("Mekoralis is closed from 8 to 21 February"); that is an ordinary rule
  message.
- `type: "data_gap"`: like in the chat.
- `type: "decline"`: a statement without a rule, or one that is already active.

A propose call replaces an open proposal or question, like a new chat message does. A candidate can hold more than
one rule entry: Wiszelka's new coconut milk comes with "first possible order: week 3", so the proposal adds the new
supply lane and blocks weeks 1 and 2 together.

`POST /signals/candidates/{id}/reject` gives `{"type": "rejected", "text": "I will not propose '...'. No rule was changed."}`.
An active constraint cannot be rejected here (reply `decline`); the planner removes the rule in the chat.

**Candidate ids come from the read call; do not hard-code them.** The id is `<reply id>--<number of the statement>`.
The model may split a reply a little differently in a fresh container (no cache yet): in the Docker test Lotavana's
3,000 limit was `--1`, on the laptop `--2`. Within one running service the reading is cached, so the ids stay the
same until the service restarts.

The constraints in the six replies (real model; cost when proposed alone, laptop run):

| Reply | Constraint | Proposed alone |
|---|---|---|
| Lotavana | at most 3,000 coconut products in total until end of March | +1,386 euros (Docker: +1,024) |
| Lotavana | +6 % on the three coconut products for orders from 1 February | +144 euros (Docker: +0, see below) |
| Castorella | at most 1,500 Coconut Water per week | +0 euros |
| Mekoralis | at most 2,500 Coconut Chips per month | +0 euros |
| Mekoralis | new: Coconut Water at 1.58 euros, MOQ 1,000, 5 weeks | +0 euros |
| Mekoralis | Tet closure "first half of February" | question (dates unclear) |
| Wiszelka | new: Coconut Milk at 1.49 euros, MOQ 2,000, 4 weeks, from week 3 | +0 euros (2 rule entries) |
| Wiszelka | winter break 15 to 28 February (weeks 7 and 8) | +515 euros |
| Brenkhof | Coconut Milk 1.52 euros for orders from 1 February | +0 euros |
| Brenkhof | Coconut Milk only in multiples of 400 | +0 euros |
| Brenkhof | maintenance closure 25 January to 7 February (weeks 4 and 5) | +202 euros |
| Siamelle | nothing useful | `useful: false` |

"+0 euros" alone is expected: the basic plan buys coconut products from Lotavana, the cheapest source, and in the
Docker run it orders all of them in week 1, so a price rise from February hits no order. The other offers matter once
Lotavana's 3,000 limit is active (see the demo tips).

## Isolation from the core and Track A

Track B is a backend-only extension. There is no Track B panel in the planner UI; use the calls above. The final
test never calls `/signals`. Track A (planner log) is the main bonus track.

- **What cannot change before approval.** Assess, read and reject do not change the active rules, the live plan or
  `GET /plan`. Propose creates one pending proposal through the same `_handle_rules` pipeline as a chat message
  (`app/agent.py:469`). Only `POST /approve` activates it. Like a chat message, a propose replaces an open proposal, also one from
  Track A.
- **Error handling.** If the model does not answer, assess and read reply with `{"type": "question", ...}` and
  store nothing. An internal error in propose gives a `decline` with "No rule was changed" and drops the pending
  proposal (`app/main.py:270-291`). Unknown ids give HTTP 404.
- **Lock trade-off.** Every `/signals` call holds the agent lock, including the model calls in assess and read
  (5 to 60 s). A judge call that arrives meanwhile waits. We accept this: the judge does not call `/signals`, and one
  lock keeps the agent state consistent.
- **Tests.** `tests_core/test_signals.py`, `tests_core/test_signals_replies.py`, `tests_core/test_signals_api.py`
  and `tests_core/test_signals_isolation.py`. See also [TRUST.md](TRUST.md#7-track-b-outside-signals-are-isolated).

## Suggested panel

Not built. This is a sketch for a possible future panel.

1. **News**: one row per item with the badge and the title. "Assess all" calls assess for each item in turn (show a
   spinner per row). Open an item: `reason`, the highlighted `quote`, `notes`, hit and may-help suppliers.
2. **Drafts**: under a relevant item, one card per draft with role, subject and the text. A clear label
   "Draft, not sent". A button "Show reply" opens the supplier's reply (step 3).
3. **Reply**: the mail text with the quotes highlighted, `summary`, and one row per candidate:
   - `constraint`: description, status badge, "Propose" and "Reject".
   - `unclear`: the question, and a hint "answer in the chat".
   - `no_change` / `not_relevant`: greyed, collapsed under "No rule".
4. The proposal appears where chat proposals appear, with the usual Approve button.
5. Reload `GET /signals/news` and `GET /signals/replies` after every propose, reject, approve and reset (the badges
   and the draft quantities depend on them).

The reply ids follow the supplier: `reply_<supplier name in lower case with underscores>`; a draft has
`supplier_id`, and a read reply has `supplier`, so the UI can link a draft to its reply.

## Demo tips

Measured with the real model and solver, in the Docker container with the final-test limits (`--cpus=4
--memory=6g`) unless the tip says "laptop". News assess took 3 to 13 s per item, reading a reply 5 to 19 s, a proposal
1.5 to 2.5 min. The container used about 470 MiB.

- **Code corrects the model.** The olive oil item: the model says "affects the plan"; code downgrades it to
  "watch" because the price rise starts on 1 April and the last plan orders are placed in the week of 29 March.
- **A trap is not a risk.** Vendimora is our customer, but a loyalty app changes no purchase: "watch", no drafts.
- **The limit moves the orders.** Approve Lotavana's 3,000 limit, then compare the coconut orders. Docker: cost
  +1,024 euros (+0.4 %), lost sales almost unchanged (4,483 -> 4,490 units). The laptop column "all 11" approved
  every constraint one after another; every plan was accepted by the checker.

  | Coconut orders | Basic plan (Docker) | After the 3,000 limit (Docker) | After all 11 constraints (laptop) |
  |---|---|---|---|
  | Lotavana (chips, water, milk) | 8,219 | 2,952 | 2,941 |
  | Castorella, Coconut Water | 867 | 3,026 | 3,007 |
  | Mekoralis, Coconut Chips | 600 | 1,746 | 2,735 |
  | Brenkhof, Coconut Milk | 0 | 1,962 | 1,200 (multiples of 400) |

  The new offers (Mekoralis water at 1.58, Wiszelka milk at 1.49) stay unused: Castorella and Brenkhof are cheaper
  and have room. That is a correct result; say so in the demo.
- **Check the euros on the demo machine.** The solves often stop at the 150 s wall-clock limit (also in Docker), so
  the basic plan and the cost lines differ a little from run to run. In the busy laptop chain one price rise even
  showed a lower cost, because the plan before it was solved worse. Run the demo steps once on the demo machine.
- **One reply, several rules, each on its own.** Lotavana: propose the 3,000 limit, approve, then the +6 %. Do not
  promise a cost for the +6 %: it is +0 euros when the plan orders Lotavana's coconut products before February.
- **Agnes asks instead of guessing.** Mekoralis' Tet closure has no dates.
- **Nothing useful is a result too.** Siamelle.

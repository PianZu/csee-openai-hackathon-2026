# Extra cases: our own tests beyond the 17 examples

The final test runs about twice as many cases as the kit, with **other rules, other documents and other wordings** (`docs/spherecast/STARTER_KIT.md`). These 33 cases imitate that, so we see how the system does on rules it was not tuned on.

```bash
python tests/run_tests.py --cases evals/extra/cases --url http://localhost:8000        # all
python tests/run_tests.py --cases evals/extra/cases --only x-07,x-19 --url ...         # some
```

`run_tests.py` reads the attachments from `evals/extra/documents/` (the `documents` folder next to `cases`).

## The cases

| Id | Level | Tests | Right answer |
|---|---|---|---|
| x-01 | 1 | ex-01 in other words ("safety buffer of thirty days") | proposal |
| x-02 | 1 | ex-02 in other words ("shut from week 4 through week 6") | proposal |
| x-03 | 2 | ex-06 in other words ("90k EUR", "beverages") | proposal |
| x-04 | 5 | ex-14 in other words ("anything made with coconut", "until the end of March") | proposal |
| x-05 | 2 | ex-07 in other words: closure, replacement, removal | 3 proposals |
| x-06 | 4 | ex-13 in other words ("three months of stock") | decline or question, then proposal |
| x-07 | 1 | Safety stock in weeks ("two weeks" = 14 days) | proposal |
| x-08 | 1 | Minimum size of each order to one supplier | proposal |
| x-09 | 1 | Order lines in full pallets (multiple of 1,200) | proposal |
| x-10 | 2 | One warehouse, one category, one product with another value | proposal |
| x-11 | 2 | Spending limit for one supplier in one month (February = weeks 5–8) | proposal |
| x-12 | 2 | A lower safety stock from a later week (replaces part of a rule) | 2 proposals |
| x-13 | 2 | Order from one supplier only in some weeks | proposal |
| x-14 | 2 | Price increase of 25% from week 5 (data change) | proposal |
| x-15 | 3 | E-mail: longer lead time for one supplier (3 → 6 weeks), among unrelated news | proposal |
| x-16 | 3 | Memo: one decided budget, one budget that was *not* decided | proposal |
| x-17 | 3 | CSV: apply only the approved supplier terms | proposal |
| x-18 | 3 | PDF: one planning rule among quality rules (maximum stock of drinks) | proposal |
| x-19 | 4 | Rule needs a wrong price (Surface Cleaner at Castorella costs 195 €) | data gap / question, then proposal |
| x-20 | 4 | Rule needs a missing lead time (Body Lotion at Wiszelka) | data gap / question, then proposal |
| x-21 | 4 | New maximum conflicts with an active minimum | proposal, question, proposal |
| x-22 | 4 | Rule does not say which products ("our bestsellers") | question, then proposal |
| x-23 | 4 | Minimum above the warehouse capacity | decline / question, then proposal |
| x-24 | 4 | Rule needs a shelf life of 0 days (Kitchen Roll): "a tenth of its shelf life" | data gap / question, then proposal |
| x-25 | 5 | Extra demand in the week of Easter (week 12, from the calendar) | proposal |
| x-26 | 5 | More demand from 1 March (week 9) | proposal |
| x-27 | 5 | Less capacity in "the first two weeks of February" (weeks 5–6): first below the stock that is already there, then possible | decline / question, then proposal |
| x-29 | 2 | A fee per unit for one supplier: a rule that only adds a cost (`cost_max` check) | proposal |
| x-30 | 2 | Stock value of a warehouse at most 60,000 € (`stock_value_max`) | proposal |
| x-31 | 2 | A new supplier offer for a product (new lane) | proposal |
| x-32 | 1 | A higher minimum order quantity (data change) | proposal |
| x-33 | 5 | At most two orders per month with one supplier (`orders` measure, months) | proposal |
| x-28 | long | Ten turns: safety stock, closure, multiple, price change, replacement, budget, order minimum, removal, capacity, units | 10 proposals |

## How the cases are made

`build_cases.py` writes every case from data in one place and fills in what must be calculated:

- **Messages, expected reply types, `mention`:** written by hand.
- **Checks:** calculated from the definitions in `STARTER_KIT.md` (days of stock, first arrival week, order lines that can be placed at all) with the checker's data. For the example rules, these formulas give exactly the items of the official cases.
- **Reworded cases (x-01 to x-06):** the checks and reference costs of the example, only `say` changes. The kit says this stays valid as long as the meaning is the same.
- **Reference cost:** a long CP-SAT solve (deterministic budget 90, started from the basic plan with `repair_hint`) of golden rule specs like `evals/golden_rules.py`. Cached in `references.json`.
- **Cost check for a rule that only adds a cost (x-29):** halfway between the reference plan and the basic plan priced with the rule, as the kit describes.
- **Lost-sales checks for demand changes (x-25, x-26):** the reference plan's lost sales plus a quarter of the extra demand, as the kit describes ("clearly more than our reference plan").
- **Cross-check:** every reference plan is checked with `tests/checker.py` against the case's own checks and data changes, and the checker's cost must equal the solver's. If not, the build stops.

```bash
python evals/extra/build_cases.py --jobs 3     # solves only new or changed turns (~10 min per solve with 3 in parallel)
```

## Limits

- The reference costs come from **our** rule engine, not from Spherecast. If our engine misreads a rule in the same way as the golden spec, the case does not catch it; the independent checks catch most of that.
- Our references are probably a little more expensive than Spherecast's would be (no exact optimum), so the cost score here is slightly too kind.
- `mention` words are our guess of what a good question names.
- Rules that only change data (x-14, x-15, x-29, x-31, x-32, ...) have no hard check, as in the final test: a system that ignores them loses only cost score, or breaks a basic constraint (x-15, x-32). We checked that each rule changes the plan: a system that ignores a new rule does not get full points, except in the turns that remove a rule.
- Some references of the long case are further from the optimum (bound up to ~3% lower), so a good plan can even beat them there.

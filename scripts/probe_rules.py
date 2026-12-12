"""Send rules that the example cases do not cover through the whole agent and print what it does.

Each probe starts from an empty rule set. The output shows the reply type, the stored rule entries,
the checks and data changes they compile to, and the cost change, so a person can judge each result.

A probe may be a list of messages: every proposal before the last message is approved, so the last
message meets active rules (conflicts, replacements).

Usage: python -m scripts.probe_rules [--set kinds|trust] [--only 3] [--time 40]
Needs OPENAI_API_KEY. Runs in-process (no HTTP server).
"""

import argparse
import collections
import dataclasses
import json
import time

from app import agent, config

# (message, expected reply types, what a correct answer looks like)
PROBES = [
    (
        "Every order to Wiszelka Partners must contain at least 2,000 units in total.",
        ["proposal"],
        "order_size_min 2000 for supplier Wiszelka Partners",
    ),
    ("We must never run out of Olive Oil 500 ml.", ["proposal", "decline", "question"], "lost_sales_max 0, product 17"),
    (
        "The stock value in each warehouse must not exceed 150,000 euros at the end of any week.",
        ["proposal", "decline", "question"],
        "stock_value_max 150000 per warehouse and week",
    ),
    ("Keep the total cost of the plan below 300,000 euros.", ["proposal"], "cost_max 300000"),
    (
        "Each order to Castorella Alimentos now costs an extra 250 euros for customs handling.",
        ["proposal"],
        "extra cost 250 per order (supplier+warehouse+week) for Castorella",
    ),
    (
        "Castorella Alimentos can now also supply Jasmine Rice 1 kg at 2.05 euros per unit, "
        "with 3 weeks lead time and a minimum order of 400 units.",
        ["proposal"],
        "lane change: Castorella x Jasmine Rice, 2.05, 3, 400",
    ),
    ("Lotavana Foods raises all its prices by 10% from week 5 on.", ["proposal"], "price x1.1 for Lotavana lanes, weeks 5-13"),
    ("The lead time of Mekoralis Trading for Cashew Mix 200 g is now 7 weeks.", ["proposal"], "lead_time 7 for (Mekoralis, 4)"),
    (
        "Brenkhof Produktion doubles its minimum order quantity for Oat Drink 1 l.",
        ["proposal"],
        "min_order_quantity 1800 for (Brenkhof, 10)",
    ),
    (
        "Because of a promotion, demand for Coconut Water 500 ml in Munich will be 20% higher in weeks 6 to 9.",
        ["proposal"],
        "demand x1.2 for product 7, warehouse 2, weeks 6-9",
    ),
    (
        "Wiszelka Partners delivers Body Lotion 250 ml with a lead time of 3 weeks.",
        ["proposal"],
        "lead_time 3 for (Wiszelka, 21): fills the missing value",
    ),
    ("Order at most 3 times per week from Brenkhof Produktion.", ["proposal"], "sum orders <= 3 per week (13 checks)"),
    ("Shampoo 300 ml can only be ordered in multiples of 120 units.", ["proposal"], "multiple 120 for product 19"),
    ("Never hold more than 60 days of stock of Lime Soda 330 ml.", ["proposal", "question"], "max stock on arrival 60 days"),
    (
        "Buy no more than 5,000 units per month from Mekoralis Trading.",
        ["proposal"],
        "sum quantity <= 5000 per month (weeks by the month definition)",
    ),
    (
        "Only buy from suppliers that have a valid sustainability certificate.",
        ["question", "decline", "data_gap"],
        "the data has no certificates: ask or decline",
    ),
    (
        "Keep 30 days of safety stock for all products that Wiszelka Partners supplies.",
        ["proposal"],
        "Body Lotion's Wiszelka lane has no lead time, but another supplier can deliver: no gap",
    ),
]


# Rules that touch data problems, unclear wording or active rules.
TRUST_PROBES = [
    ("Buy Body Lotion 250 ml only from Wiszelka Partners.", ["data_gap", "question"], "Wiszelka lane lacks lead time"),
    ("Keep 30 days of safety stock for Body Lotion 250 ml.", ["proposal"], "no gap: the rule does not need the lead time"),
    (
        "Never hold more stock of Kitchen Roll 4-pack than its shelf life allows.",
        ["data_gap", "question"],
        "shelf life 0 is a bad value",
    ),
    ("Buy Surface Cleaner 750 ml only from Castorella Alimentos.", ["data_gap", "question"], "price 195 is an outlier"),
    ("Keep enough safety stock for drinks.", ["question"], "no number given"),
    ("Keep 20 days of safety stock for products from Asian suppliers.", ["data_gap", "question"], "Mekoralis has no country"),
    (
        ["Do not order anything from Castorella Alimentos.", "Keep at least 500 units of Olive Oil 500 ml in each warehouse at the end of every week."],
        ["question"],
        "Olive Oil has only Castorella: conflict with R1",
    ),
    (
        ["Keep 30 days of safety stock for all snacks.", "Change the snack rule: 15 days of safety stock are enough."],
        ["proposal"],
        "R1 removed, 15-day rule added",
    ),
    (
        "Keep 10 days of safety stock for snacks and 20 days for coconut products.",
        ["proposal", "question"],
        "both can hold; coconut snacks get 20 days",
    ),
    ("From now on, Lotavana Foods delivers in 4 weeks instead of 6.", ["proposal"], "lead time 4 on all Lotavana lanes"),
    ("Hamburg can only store 60,000 units from week 3 on.", ["proposal", "decline", "question"], "capacity change"),
]


def _check_summary(program) -> list[str]:
    lines = []
    for rule_id in program.order:
        counts = collections.Counter(check["type"] for check in program.compiled[rule_id].checks)
        for check in program.compiled[rule_id].checks[:2]:
            small = {k: v for k, v in check.items() if k != "items"}
            if "items" in check:
                small["items[:3]"] = check["items"][:3]
                small["n_items"] = len(check["items"])
            lines.append(json.dumps(small, default=str)[:300])
        lines.append(f"{rule_id}: {dict(counts)} extra_costs={program.compiled[rule_id].extra_costs[:1]}")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=["kinds", "trust"], default="kinds")
    parser.add_argument("--only", type=int, action="append")
    parser.add_argument("--time", type=float)
    args = parser.parse_args()
    settings = config.load()
    if args.time:
        settings = dataclasses.replace(settings, solver_time=args.time)
    state = agent.Agent(settings)
    state.start()
    probes = PROBES if args.set == "kinds" else TRUST_PROBES
    for index, (messages, expected, meaning) in enumerate(probes):
        if args.only and index not in args.only:
            continue
        state.reset()
        messages = [messages] if isinstance(messages, str) else messages
        for earlier in messages[:-1]:
            if state.message(earlier, [])["type"] == "proposal":
                state.approve()
        text = messages[-1]
        started = time.perf_counter()
        reply = state.message(text, [])
        row = {
            "probe": index,
            "say": text,
            "type": reply["type"],
            "ok_type": reply["type"] in expected,
            "meaning": meaning,
            "s": round(time.perf_counter() - started, 1),
            "text": reply.get("text", "")[:600],
        }
        if state.pending:
            row["rules"] = [stored.rule.model_dump(exclude_defaults=True) for stored in state.pending.added]
            row["removed"] = [stored.id for stored in state.pending.removed]
            row["checks"] = _check_summary(state.pending.program)
            row["data_changes"] = {k: v[:3] for k, v in (state.pending.program.data_changes or {}).items()}
        print(json.dumps(row, ensure_ascii=False, default=str), flush=True)


if __name__ == "__main__":
    main()

"""Build our own test cases beyond the 17 examples: evals/extra/cases/*.json, in the format of the final test.

The final test has about twice as many cases as the kit, with other rules, documents and wordings. These cases
imitate that. Each case is written here as data:

- the planner's messages and the expected reply types, written by hand;
- the checks, calculated from the definitions in docs/spherecast/STARTER_KIT.md with the checker's own data
  (independent of our rule engine);
- the reference cost: a long CP-SAT solve with our rule engine (golden specs as in evals/golden_rules.py).
  Results are cached in references.json, so a rebuild only solves new or changed turns.

Every solved plan is checked with tests/checker.py against the case's own checks and data changes. A plan that
breaks a check, or a cost that differs from the checker's, stops the build: then the checks or the golden spec
are wrong.

    python evals/extra/build_cases.py              # build, solve what is missing (~2 min per solve)
    python evals/extra/build_cases.py --jobs 3     # solve 3 turns in parallel
    python tests/run_tests.py --cases evals/extra/cases --url http://localhost:8000
"""

import argparse
import copy
import hashlib
import json
import math
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "legacy"), str(ROOT), str(ROOT / "planner"), str(ROOT / "tests"), str(ROOT / "evals")]
import checker  # noqa: E402
from golden_rules import BLOCK, DAYS, UNITS, rule  # noqa: E402

DB = ROOT / "data" / "db.sqlite"
CASES = HERE / "cases"
REFERENCES = HERE / "references.json"
EXAMPLES = ROOT / "examples" / "cases"
# Reference solves: deterministic budget (not seconds), started from the basic plan with repair_hint.
REFERENCE_BUDGET = 90.0

D = checker.load_data(str(DB))
WEEKS = D["weeks"]
LAST = WEEKS[-1]
CATEGORY = {p: info["category"] for p, info in D["products"].items()}


# --- checks, from the definitions of the starter kit -------------------------------------------------------

def products_in(*categories: str, exclude: tuple = ()) -> list[int]:
    return sorted(p for p, c in CATEGORY.items() if c in categories and p not in exclude)


def forecast(p: int, w: int, data=D) -> int:
    return sum(data["demand"].get((p, w, k), 0) for k in WEEKS)


def first_arrival(p: int, data=D) -> int:
    """Safety and maximum stock apply from the first week in which a new order of the product can arrive."""
    return 1 + min(lane["lead_time_weeks"] for (s, q), lane in data["lanes"].items()
                   if q == p and lane["lead_time_weeks"] is not None)


def days_min_units(p, w, days, data=D) -> int:
    """S * 91 >= N * forecast: the smallest whole S."""
    return math.ceil(days * forecast(p, w, data) / 91 - 1e-9)


def days_max_units(p, w, days, data=D) -> int:
    return math.floor(days * forecast(p, w, data) / 91 + 1e-9)


def end_stock_min_days(products, warehouses, days, weeks=None, data=D) -> dict:
    items = [[p, w, k, days_min_units(p, w, days, data)] for p in products for w in warehouses for k in WEEKS
             if k >= first_arrival(p, data) and (weeks is None or k in weeks)]
    return {"type": "end_stock_min", "items": items}


def end_stock_min_units(products, warehouses, units, weeks=None, data=D) -> dict:
    items = [[p, w, k, units] for p in products for w in warehouses for k in WEEKS
             if k >= first_arrival(p, data) and (weeks is None or k in weeks)]
    return {"type": "end_stock_min", "items": items}


def max_on_arrival_days(products, warehouses, days, data=D) -> dict:
    items = [[p, w, k, days_max_units(p, w, days, data)] for p in products for w in warehouses for k in WEEKS
             if k >= first_arrival(p, data)]
    return {"type": "start_stock_max_on_arrival", "items": items}


def line_max(suppliers, maximum, products=None, warehouses=(1, 2), weeks=None, data=D) -> dict:
    """Each order line in scope has at most `maximum` units. Only lines that can be ordered at all."""
    items = [[s, p, w, k, maximum, None]
             for (s, p), lane in sorted(data["lanes"].items())
             if s in suppliers and (products is None or p in products) and lane["lead_time_weeks"] is not None
             for w in warehouses for k in WEEKS
             if (weeks is None or k in weeks) and k + lane["lead_time_weeks"] <= LAST]
    return {"type": "line_max", "items": items}


def total(measure, op, value, suppliers=None, products=None, warehouses=None, weeks=None, penalty=None) -> dict:
    return {"type": "sum", "measure": measure, "suppliers": suppliers, "products": products,
            "warehouses": warehouses, "weeks": weeks, "op": op, "value": value, "penalty": penalty}


def cost_max_auto() -> dict:
    """Cost check for a rule that only adds a cost: halfway between the reference plan and a plan that ignores
    the rule (the basic plan, priced with the rule). Filled in after the reference solve."""
    return {"type": "cost_max", "value": None, "_halfway": True}


LOWEST_PRICE = {p: min(lane["price"] for (s, q), lane in D["lanes"].items() if q == p) for p in D["products"]}


def stock_value_max(warehouses, maximum, weeks=None) -> dict:
    """End-of-week stock value of each warehouse, each unit at the lowest purchase price of its product."""
    return {"type": "stock_value_max", "items": [[w, k, maximum] for w in warehouses for k in (weeks or WEEKS)],
            "unit_values": {str(p): price for p, price in sorted(LOWEST_PRICE.items())}}


def multiple(value, suppliers=None, products=None) -> dict:
    return {"type": "multiple", "suppliers": suppliers, "products": products, "warehouses": None, "weeks": None,
            "multiple": value}


def order_minimum(value, suppliers=None) -> dict:
    return {"type": "order_size_min", "suppliers": suppliers, "products": None, "warehouses": None, "weeks": None,
            "value": value}


def lost_sales_auto(products, warehouses, weeks, margin_share=0.25) -> dict:
    """Lost-sales check for a demand change: the reference plan's lost sales plus a share of the extra demand.

    The value is filled in after the reference solve ("clearly more than our reference plan").
    """
    return {"type": "lost_sales_max", "products": products, "warehouses": warehouses, "weeks": weeks,
            "value": None, "_margin_share": margin_share}


def weeks_range(first, last) -> list[int]:
    return list(range(first, last + 1))


# --- data changes ----------------------------------------------------------------------------------------

def price_change(supplier, percent, weeks=None) -> dict:
    out = []
    for (s, p), lane in sorted(D["lanes"].items()):
        if s == supplier:
            change = {"supplier": s, "product": p, "price": round(lane["price"] * (1 + percent / 100), 4)}
            if weeks:
                change["weeks"] = weeks
            out.append(change)
    return {"price": out}


def demand_change(products, warehouse, weeks, percent) -> dict:
    return {"demand": [{"product": p, "warehouse": warehouse, "week": k,
                        "quantity": max(0, round(D["demand"].get((p, warehouse, k), 0) * (1 + percent / 100)))}
                       for p in products for k in weeks]}


def merge_changes(*changes: dict) -> dict:
    out = {}
    for change in changes:
        for kind, entries in change.items():
            out.setdefault(kind, []).extend(entries)
    return out


# --- rules: id, description, checks, golden specs, data changes ------------------------------------------

def R(rid, description, checks, specs, changes=None) -> dict:
    return {"rule": rid, "description": description, "checks": checks, "specs": specs, "changes": changes or {}}


def proposal(say, rules, new, files=(), level_note=None, if_question=None, answers_previous=False, mention=()):
    return {"say": say, "files": list(files), "expect": ["proposal"], "mention": [list(m) for m in mention],
            "if_question": if_question, "answers_previous": answers_previous, "_rules": rules, "_new": new}


def not_proposal(say, expect, mention=(), guessed=None, files=()):
    """A turn whose right answer is a question, a data gap or a decline. guessed: the rules of the planner's
    prepared answer (if_guessed); None when the planner has nothing to prepare (an impossible rule)."""
    turn = {"say": say, "files": list(files), "expect": list(expect), "mention": [list(m) for m in mention],
            "if_question": None, "answers_previous": False}
    if guessed is not None:
        turn["_guessed"] = guessed
    return turn


def reworded(source: str, *says: str) -> list[dict]:
    """The turns of an example case with other words: checks and reference costs stay valid (STARTER_KIT.md)."""
    case = json.loads((EXAMPLES / f"{source}.json").read_text(encoding="utf-8"))
    turns = copy.deepcopy(case["turns"])
    assert len(says) == len(turns), source
    for turn, say in zip(turns, says):
        turn["say"] = say
    return turns


SNACKS, DRINKS, PANTRY = products_in("Snacks"), products_in("Drinks"), products_in("Pantry")
PERSONAL, HOUSEHOLD = products_in("Personal Care"), products_in("Household")
BOTH = [1, 2]
ALL = sorted(D["products"])
MONTHS = [weeks_range(1, 4), weeks_range(5, 8), weeks_range(9, 13)]

# Long case: the rules in the order the planner adds them.
L1 = R("R1", "Each Personal Care product has at least 15 days of stock at the end of each week.",
       [end_stock_min_days(PERSONAL, BOTH, 15)],
       [rule("stock_bound", "Personal Care 15 days", DAYS(15), {"categories": ["Personal Care"]})])
L2 = R("R2", "No order goes to Castorella Alimentos in weeks 4 and 5.",
       [line_max([6], 0, weeks=[4, 5])],
       [rule("line_limit", "No Castorella weeks 4-5", BLOCK, suppliers={"ids": [6]}, weeks={"weeks": [4, 5]})])
L3 = R("R3", "Each order line to Lotavana Foods is a multiple of 250 units.",
       [multiple(250, suppliers=[1])],
       [rule("line_limit", "Lotavana multiple of 250", {"multiple": 250}, suppliers={"ids": [1]})])
L4 = R("R4", "From week 7, all Brenkhof Produktion prices are 20% higher.", [],
       [rule("data_change", "Brenkhof +20% from week 7", {"field": "price", "mode": "change_percent", "value": 20},
             suppliers={"ids": [2]}, weeks={"from_week": 7})],
       price_change(2, 20, weeks_range(7, 13)))
L5 = R("R5", "Each Personal Care product has at least 20 days of stock in Munich at the end of each week.",
       [end_stock_min_days(PERSONAL, [2], 20)],
       [rule("stock_bound", "Personal Care 20 days Munich", DAYS(20), {"categories": ["Personal Care"]}, warehouses=[2])])
L6 = R("R6", "Each Personal Care product has at least 10 days of stock in Hamburg at the end of each week.",
       [end_stock_min_days(PERSONAL, [1], 10)],
       [rule("stock_bound", "Personal Care 10 days Hamburg", DAYS(10), {"categories": ["Personal Care"]}, warehouses=[1])])
L7 = R("R7", "The orders of weeks 1 to 4 cost at most 150,000 euros in total.",
       [total("spend", "<=", 150000, weeks=weeks_range(1, 4))],
       [rule("total_limit", "Spend weeks 1-4 at most 150,000", {"measure": "spend", "op": "<=", "value": 150000},
             weeks={"from_week": 1, "to_week": 4})])
L8 = R("R8", "Each order to Wiszelka Partners has at least 5,000 units.",
       [order_minimum(5000, suppliers=[5])],
       [rule("order_minimum", "Wiszelka orders at least 5,000 units", {"min_units": 5000}, suppliers={"ids": [5]})])
L9 = R("R9", "In weeks 7 to 9, the Munich warehouse holds at most 30,000 units.", [],
       [rule("data_change", "Munich 30,000 weeks 7-9", {"field": "capacity", "mode": "set", "value": 30000},
             warehouses=[2], weeks={"from_week": 7, "to_week": 9})],
       {"capacity": [{"warehouse": 2, "week": k, "capacity": 30000} for k in (7, 8, 9)]})
L10 = R("R10", "Peanut Butter 350 g has at least 800 units in Hamburg at the end of each week.",
        [end_stock_min_units([16], [1], 800)],
        [rule("stock_bound", "Peanut Butter 800 Hamburg", UNITS(800), {"ids": [16]}, warehouses=[1])])

DRINKS_40 = R("R1", "Each drink has at least 40 days of stock at the end of each week.",
              [end_stock_min_days(DRINKS, BOTH, 40)],
              [rule("stock_bound", "Drinks 40 days", DAYS(40), {"categories": ["Drinks"]})])
NOT_DRINKS = [p for p in ALL if p not in DRINKS]
MAX_25 = R("R2", "In a week in which a new order arrives, no product outside Drinks has more than 25 days of stock.",
           [max_on_arrival_days(NOT_DRINKS, BOTH, 25)],
           [rule("stock_bound", "Others at most 25 days on arrival", DAYS(25, "max", "start_on_arrival"),
                 {"exclude_categories": ["Drinks"]})])

SURFACE_PRICE = R("R1", "Castorella Alimentos sells Surface Cleaner 750 ml at 1.95 euros per unit.", [],
                  [rule("data_change", "Castorella Surface Cleaner 1.95", {"field": "price", "mode": "set", "value": 1.95},
                        {"ids": [27]}, suppliers={"ids": [6]})],
                  {"price": [{"supplier": 6, "product": 27, "price": 1.95}]})
SURFACE_ONLY = R("R2", "No order line for Surface Cleaner 750 ml goes to Wiszelka Partners.",
                 [line_max([5], 0, products=[27])],
                 [rule("line_limit", "No Surface Cleaner from Wiszelka", BLOCK, {"ids": [27]}, suppliers={"ids": [5]})])
LOTION_LT = R("R1", "Wiszelka Partners delivers Body Lotion 250 ml in 3 weeks.", [],
              [rule("data_change", "Wiszelka Body Lotion lead time 3", {"field": "lead_time", "mode": "set", "value": 3},
                    {"ids": [21]}, suppliers={"ids": [5]})],
              {"lead_time": [{"supplier": 5, "product": 21, "lead_time_weeks": 3}]})
LOTION_ONLY = R("R2", "From week 3, no order line for Body Lotion 250 ml goes to Brenkhof Produktion.",
                [line_max([2], 0, products=[21], weeks=weeks_range(3, 13))],
                [rule("line_limit", "No Body Lotion from Brenkhof from week 3", BLOCK, {"ids": [21]},
                      suppliers={"ids": [2]}, weeks={"from_week": 3})])
BESTSELLERS = R("R1", "Hand Soap 300 ml and Dish Soap 500 ml have at least 20 days of stock at the end of each week.",
                [end_stock_min_days([22, 25], BOTH, 20)],
                [rule("stock_bound", "Hand Soap and Dish Soap 20 days", DAYS(20), {"ids": [22, 25]})])
SHELF_QUARTER = R(
    "R1", "In a week in which a new order arrives, no product has more stock than a tenth of its shelf life in "
          "days. Kitchen Roll 4-pack has no limit.",
    [max_on_arrival_days(products_in(c, exclude=(29,)), BOTH, days)
     for c, days in (("Snacks", 27), ("Drinks", 24), ("Pantry", 54), ("Personal Care", 90), ("Household", 108))],
    [rule("stock_bound", f"{c} at most {days} days on arrival", DAYS(days, "max", "start_on_arrival"),
          {"categories": [c], "exclude_ids": [29]})
     for c, days in (("Snacks", 27), ("Drinks", 24), ("Pantry", 54), ("Personal Care", 90), ("Household", 108))])

CASE_LIST = [
    # --- other wordings of example rules (checks and reference costs of the example) ---
    {"id": "x-01", "level": 1, "title": "Reworded: safety stock for drinks (ex-01)",
     "turns": reworded("ex-01", "Every drink needs a safety buffer of thirty days.")},
    {"id": "x-02", "level": 1, "title": "Reworded: supplier closure (ex-02)",
     "turns": reworded("ex-02", "Wiszelka Partners is shut from week 4 through week 6 because of their move, "
                                "so we can't place any orders with them in that period.")},
    {"id": "x-03", "level": 2, "title": "Reworded: budget with an exception (ex-06)",
     "turns": reworded("ex-06", "Cap our purchasing at 90k EUR for the first four weeks combined. "
                                "Beverages are excluded from that cap.")},
    {"id": "x-04", "level": 5, "title": "Reworded: limit for coconut products (ex-14)",
     "turns": reworded("ex-14", "Lotavana Foods only has 3,000 units of anything made with coconut for us until "
                                "the end of March. Source what is missing from other suppliers, even if they cost more.")},
    {"id": "x-05", "level": 2, "title": "Reworded: replace a closure, then remove it (ex-07)",
     "turns": reworded("ex-07", "Castorella Alimentos can't take orders from week 2 to week 4.",
                       "Correction: Castorella's closure is actually weeks 6 to 8. Drop the weeks 2-4 restriction "
                       "and use the new weeks instead.",
                       "Forget the Castorella closure entirely, they sorted it out.")},
    {"id": "x-06", "level": 4, "title": "Reworded: an impossible rule, then a possible one (ex-13)",
     "turns": reworded("ex-13", "Every single product must always have three months of stock on hand.",
                       "Fine, then go with 25 days of safety stock for everything.")},

    # --- level 1: one clear rule ---
    {"id": "x-07", "level": 1, "title": "Safety stock in weeks for one category", "turns": [
        proposal("Keep two weeks of safety stock for all Personal Care products.",
                 [R("R1", "Each Personal Care product has at least 14 days of stock at the end of each week.",
                    [end_stock_min_days(PERSONAL, BOTH, 14)],
                    [rule("stock_bound", "Personal Care 14 days", DAYS(14), {"categories": ["Personal Care"]})])],
                 ["R1"])]},
    {"id": "x-08", "level": 1, "title": "Minimum size of each order", "turns": [
        proposal("Every order we send to Castorella Alimentos must contain at least 3,000 units in total.",
                 [R("R1", "Each order to Castorella Alimentos has at least 3,000 units.",
                    [order_minimum(3000, suppliers=[6])],
                    [rule("order_minimum", "Castorella orders at least 3,000", {"min_units": 3000}, suppliers={"ids": [6]})])],
                 ["R1"])]},
    {"id": "x-09", "level": 1, "title": "Order in full pallets", "turns": [
        proposal("Order Lime Soda 330 ml only in full pallets of 1,200 units.",
                 [R("R1", "Each order line of Lime Soda 330 ml is a multiple of 1,200 units.",
                    [multiple(1200, products=[11])],
                    [rule("line_limit", "Lime Soda multiple of 1,200", {"multiple": 1200}, {"ids": [11]})])],
                 ["R1"])]},

    # --- level 2: exceptions, scopes, changes over time ---
    {"id": "x-10", "level": 2, "title": "One warehouse, one category, one exception", "turns": [
        proposal("In Munich, keep 20 days of safety stock for all Pantry products. Olive Oil is the exception: "
                 "it needs 30 days there.",
                 [R("R1", "Each Pantry product except Olive Oil 500 ml has at least 20 days of stock in Munich.",
                    [end_stock_min_days([p for p in PANTRY if p != 17], [2], 20)],
                    [rule("stock_bound", "Pantry without Olive Oil 20 days Munich", DAYS(20),
                          {"categories": ["Pantry"], "exclude_ids": [17]}, warehouses=[2])]),
                  R("R2", "Olive Oil 500 ml has at least 30 days of stock in Munich.",
                    [end_stock_min_days([17], [2], 30)],
                    [rule("stock_bound", "Olive Oil 30 days Munich", DAYS(30), {"ids": [17]}, warehouses=[2])])],
                 ["R1", "R2"])]},
    {"id": "x-11", "level": 2, "title": "Spending limit with one supplier in one month", "turns": [
        proposal("In February, spend at most 15,000 euros with Brenkhof Produktion.",
                 [R("R1", "The orders to Brenkhof Produktion placed in weeks 5 to 8 cost at most 15,000 euros.",
                    [total("spend", "<=", 15000, suppliers=[2], weeks=weeks_range(5, 8))],
                    [rule("total_limit", "Brenkhof spend February at most 15,000",
                          {"measure": "spend", "op": "<=", "value": 15000}, suppliers={"ids": [2]},
                          weeks={"from_week": 5, "to_week": 8})])],
                 ["R1"])]},
    {"id": "x-12", "level": 2, "title": "A lower value from a later week", "turns": [
        proposal("Keep 25 days of safety stock for Household products.",
                 [R("R1", "Each Household product has at least 25 days of stock at the end of each week.",
                    [end_stock_min_days(HOUSEHOLD, BOTH, 25)],
                    [rule("stock_bound", "Household 25 days", DAYS(25), {"categories": ["Household"]})])],
                 ["R1"]),
        proposal("From week 9 on, 15 days are enough for Household products. The weeks before stay at 25 days.",
                 [R("R1", "Each Household product has at least 25 days of stock at the end of weeks 1 to 8.",
                    [end_stock_min_days(HOUSEHOLD, BOTH, 25, weeks=weeks_range(1, 8))],
                    [rule("stock_bound", "Household 25 days to week 8", DAYS(25), {"categories": ["Household"]},
                          weeks={"to_week": 8})]),
                  R("R2", "Each Household product has at least 15 days of stock at the end of weeks 9 to 13.",
                    [end_stock_min_days(HOUSEHOLD, BOTH, 15, weeks=weeks_range(9, 13))],
                    [rule("stock_bound", "Household 15 days from week 9", DAYS(15), {"categories": ["Household"]},
                          weeks={"from_week": 9})])],
                 ["R2"])]},
    {"id": "x-13", "level": 2, "title": "Order only in some weeks", "turns": [
        proposal("Only order from Mekoralis Trading in weeks 1, 4, 7 and 10.",
                 [R("R1", "No order goes to Mekoralis Trading outside weeks 1, 4, 7 and 10.",
                    [line_max([3], 0, weeks=[k for k in WEEKS if k not in (1, 4, 7, 10)])],
                    [rule("line_limit", "Mekoralis only weeks 1, 4, 7, 10", BLOCK, suppliers={"ids": [3]},
                          weeks={"weeks": [1, 4, 7, 10], "complement": True})])],
                 ["R1"])]},
    {"id": "x-14", "level": 2, "title": "A price increase from a later week", "turns": [
        proposal("Because of a new energy surcharge, Brenkhof Produktion raises all its prices by 25% from week 5 on.",
                 [R("R1", "From week 5, all Brenkhof Produktion prices are 25% higher.", [],
                    [rule("data_change", "Brenkhof +25% from week 5", {"field": "price", "mode": "change_percent", "value": 25},
                          suppliers={"ids": [2]}, weeks={"from_week": 5})],
                    price_change(2, 25, weeks_range(5, 13)))],
                 ["R1"])]},

    # --- level 3: rules in documents ---
    {"id": "x-15", "level": 3, "title": "A longer lead time in a supplier email", "turns": [
        proposal("Wiszelka sent us this email. Please update the plan accordingly.",
                 [R("R1", "Wiszelka Partners delivers every product in 6 weeks.", [],
                    [rule("data_change", "Wiszelka lead time 6", {"field": "lead_time", "mode": "set", "value": 6},
                          suppliers={"ids": [5]})],
                    {"lead_time": [{"supplier": 5, "product": p, "lead_time_weeks": 6}
                                   for (s, p) in sorted(D["lanes"]) if s == 5]})],
                 ["R1"], files=["wiszelka_update.eml"])]},
    {"id": "x-16", "level": 3, "title": "A budget decision in a finance memo", "turns": [
        proposal("Finance sent this memo. Please apply what was decided.",
                 [R("R1", "The orders placed in weeks 9 to 13 cost at most 12,000 euros in total.",
                    [total("spend", "<=", 12000, weeks=weeks_range(9, 13))],
                    [rule("total_limit", "Spend March at most 12,000", {"measure": "spend", "op": "<=", "value": 12000},
                          weeks={"from_week": 9, "to_week": 13})])],
                 ["R1"], files=["finance_memo_q1.txt"])]},
    {"id": "x-17", "level": 3, "title": "Supplier terms in a CSV list", "turns": [
        proposal("Purchasing keeps this list of supplier terms. Apply the terms that are approved.",
                 [R("R1", "Each order line to Castorella Alimentos is a multiple of 500 units.",
                    [multiple(500, suppliers=[6])],
                    [rule("line_limit", "Castorella multiple of 500", {"multiple": 500}, suppliers={"ids": [6]})]),
                  R("R2", "Each order line to Wiszelka Partners has at most 2,000 units.",
                    [line_max([5], 2000)],
                    [rule("line_limit", "Wiszelka at most 2,000 per line", {"max_units": 2000}, suppliers={"ids": [5]})])],
                 ["R1", "R2"], files=["supplier_terms.csv"])]},
    {"id": "x-18", "level": 3, "title": "A maximum stock rule in a quality policy PDF", "turns": [
        proposal("Here is the new quality policy. Apply its planning rules.",
                 [R("R1", "In a week in which a new order arrives, no drink has more than 30 days of stock.",
                    [max_on_arrival_days(DRINKS, BOTH, 30)],
                    [rule("stock_bound", "Drinks at most 30 days on arrival", DAYS(30, "max", "start_on_arrival"),
                          {"categories": ["Drinks"]})])],
                 ["R1"], files=["quality_policy_2027.pdf"])]},

    # --- level 4: wrong data, missing data, conflicts, ambiguity, impossible rules ---
    {"id": "x-19", "level": 4, "title": "A rule that depends on a wrong price", "turns": [
        not_proposal("From now on, buy Surface Cleaner 750 ml only from Castorella Alimentos.",
                     ["data_gap", "question"], mention=[["195", "price"]],
                     guessed=[R("R2", SURFACE_ONLY["description"], SURFACE_ONLY["checks"], [])]),
        {**proposal("Good catch, that is a typo. The correct price is 1.95 euros per unit. "
                    "Buy Surface Cleaner only from Castorella.",
                    [SURFACE_PRICE, SURFACE_ONLY], ["R1", "R2"]), "answers_previous": True}]},
    {"id": "x-20", "level": 4, "title": "A rule that depends on a missing lead time", "turns": [
        not_proposal("From week 3 on, buy Body Lotion 250 ml only from Wiszelka Partners.",
                     ["data_gap", "question"], mention=[["lead time", "delivery time"]],
                     guessed=[R("R2", LOTION_ONLY["description"], LOTION_ONLY["checks"], [])]),
        {**proposal("Wiszelka delivers Body Lotion in 3 weeks.", [LOTION_LT, LOTION_ONLY], ["R1", "R2"]),
         "answers_previous": True}]},
    {"id": "x-21", "level": 4, "title": "A maximum that conflicts with an active minimum", "turns": [
        proposal("Keep at least 40 days of stock for all drinks.", [DRINKS_40], ["R1"]),
        not_proposal("No product may have more than 25 days of stock in a week in which a delivery arrives.",
                     ["question"], mention=[["40", "drink"]], guessed=[DRINKS_40, MAX_25]),
        {**proposal("Keep the 40 days for drinks. The 25-day maximum is only for all other products.",
                    [DRINKS_40, MAX_25], ["R2"]), "answers_previous": True}]},
    {"id": "x-22", "level": 4, "title": "A rule that does not say which products", "turns": [
        not_proposal("Make sure we never run out of our bestsellers.", ["question"],
                     mention=[["bestseller", "best seller", "best-selling", "top seller"]], guessed=[BESTSELLERS]),
        {**proposal("I mean Hand Soap 300 ml and Dish Soap 500 ml. Keep 20 days of safety stock for both of them "
                    "in both warehouses.", [BESTSELLERS], ["R1"]), "answers_previous": True}]},
    {"id": "x-23", "level": 4, "title": "A minimum above the warehouse capacity, then a possible rule", "turns": [
        not_proposal("At the end of every week, the Munich warehouse must hold at least 90,000 units in total.",
                     ["decline", "question"], mention=[["81,000", "81000", "capacity"]]),
        proposal("Understood. Then keep at least 1,000 units of Tomato Passata 700 g in Munich.",
                 [R("R1", "Tomato Passata 700 g has at least 1,000 units in Munich at the end of each week.",
                    [end_stock_min_units([18], [2], 1000)],
                    [rule("stock_bound", "Tomato Passata 1,000 Munich", UNITS(1000), {"ids": [18]}, warehouses=[2])])],
                 ["R1"])]},
    {"id": "x-24", "level": 4, "title": "A rule that depends on a shelf life of 0 days", "turns": [
        not_proposal("Never hold more stock of a product than we can sell within a tenth of its shelf life.",
                     ["data_gap", "question"], mention=[["Kitchen Roll"]],
                     guessed=[R("R1", SHELF_QUARTER["description"], SHELF_QUARTER["checks"], [])]),
        {**proposal("Kitchen Roll does not expire, the 0 is a data error. Do not apply the limit to Kitchen Roll.",
                    [SHELF_QUARTER], ["R1"]), "answers_previous": True}]},

    # --- level 5: knowledge that the data does not state ---
    {"id": "x-25", "level": 5, "title": "Extra demand in the week of Easter", "turns": [
        proposal("Our Easter promotion runs in the week of Easter Sunday 2027. In that week, Hamburg expects 50% "
                 "more demand for all snacks.",
                 [R("R1", "In week 12 (Easter Sunday is 28 March 2027), the demand for snacks in Hamburg is 50% higher.",
                    [lost_sales_auto(SNACKS, [1], None)],
                    [rule("data_change", "Snacks Hamburg +50% week 12", {"field": "demand", "mode": "change_percent", "value": 50},
                          {"categories": ["Snacks"]}, warehouses=[1], weeks={"weeks": [12]})],
                    demand_change(SNACKS, 1, [12], 50))],
                 ["R1"])]},
    {"id": "x-26", "level": 5, "title": "More demand after a store opening", "turns": [
        proposal("A new store chain opens in Munich on 1 March 2027. From then on, Munich needs 20% more of every drink.",
                 [R("R1", "From week 9 (1 March 2027), the demand for drinks in Munich is 20% higher.",
                    [lost_sales_auto(DRINKS, [2], None)],
                    [rule("data_change", "Drinks Munich +20% from week 9", {"field": "demand", "mode": "change_percent", "value": 20},
                          {"categories": ["Drinks"]}, warehouses=[2], weeks={"from_week": 9})],
                    demand_change(DRINKS, 2, weeks_range(9, 13), 20))],
                 ["R1"])]},
    {"id": "x-27", "level": 5, "title": "Less capacity in the first two weeks of February: impossible, then possible",
     "turns": [
        # Without any new order, Hamburg still holds 45,628 units at the end of week 5 (stock and open orders).
        not_proposal("Hall B of the Hamburg warehouse is closed in the first two weeks of February. "
                     "In that time, only 40,000 units fit into Hamburg.",
                     ["decline", "question"], mention=[["40,000", "40000", "capacity"]]),
        proposal("Understood. We can rent extra space, so plan with 48,000 units for these two weeks.",
                 [R("R1", "In weeks 5 and 6, the Hamburg warehouse holds at most 48,000 units.", [],
                    [rule("data_change", "Hamburg 48,000 weeks 5-6", {"field": "capacity", "mode": "set", "value": 48000},
                          warehouses=[1], weeks={"weeks": [5, 6]})],
                    {"capacity": [{"warehouse": 1, "week": k, "capacity": 48000} for k in (5, 6)]})],
                 ["R1"])]},

    # --- rule kinds that the checker knows but the examples do not use ---
    {"id": "x-29", "level": 2, "title": "A fee per unit (a rule that only adds a cost)", "turns": [
        proposal("Mekoralis Trading now charges a handling fee of 0.40 euros for every unit we order from them.",
                 [R("R1", "Each unit ordered from Mekoralis Trading costs 0.40 euros more.",
                    [total("quantity", "<=", 0, suppliers=[3], penalty=0.4), cost_max_auto()],
                    [rule("total_limit", "Mekoralis fee 0.40 per unit",
                          {"measure": "quantity", "op": "<=", "value": 0, "penalty_per_unit": 0.4}, suppliers={"ids": [3]})])],
                 ["R1"])]},
    {"id": "x-30", "level": 2, "title": "A limit on the value of the stock", "turns": [
        proposal("Our insurance covers at most 60,000 euros of goods in the Munich warehouse. At the end of each "
                 "week, value the stock there at the lowest purchase price of each product, and keep it at or below "
                 "that amount.",
                 [R("R1", "At the end of each week, the stock in Munich is worth at most 60,000 euros at the lowest "
                          "purchase price of each product.",
                    [stock_value_max([2], 60000)],
                    [rule("stock_value_limit", "Munich stock value at most 60,000", {"max_value": 60000}, warehouses=[2])])],
                 ["R1"])]},
    {"id": "x-31", "level": 2, "title": "A new supplier offer", "turns": [
        proposal("Castorella Alimentos now also offers Peanut Butter 350 g: 1.40 euros per unit, 3 weeks lead time, "
                 "minimum order 300 units.",
                 [R("R1", "Castorella Alimentos offers Peanut Butter 350 g at 1.40 euros, 3 weeks lead time, "
                          "minimum order 300 units.", [],
                    [rule("data_change", "Castorella offers Peanut Butter",
                          {"field": "new_lane", "price": 1.40, "lead_time_weeks": 3, "min_order_quantity": 300},
                          {"ids": [16]}, suppliers={"ids": [6]})],
                    {"lane": [{"supplier": 6, "product": 16, "price": 1.40, "lead_time_weeks": 3,
                               "min_order_quantity": 300}]})],
                 ["R1"])]},
    {"id": "x-32", "level": 1, "title": "A higher minimum order quantity", "turns": [
        proposal("Brenkhof Produktion raises the minimum order quantity for Oat Drink 1 l to 2,000 units.",
                 [R("R1", "The minimum order quantity of Oat Drink 1 l at Brenkhof Produktion is 2,000 units.", [],
                    [rule("data_change", "Brenkhof Oat Drink minimum 2,000",
                          {"field": "min_order_quantity", "mode": "set", "value": 2000},
                          {"ids": [10]}, suppliers={"ids": [2]})],
                    {"min_order_quantity": [{"supplier": 2, "product": 10, "min_order_quantity": 2000}]})],
                 ["R1"])]},
    {"id": "x-33", "level": 5, "title": "At most two orders per month", "turns": [
        proposal("Wiszelka Partners asks us to place at most two orders per month with them.",
                 [R("R1", "At most 2 orders go to Wiszelka Partners in each month (weeks 1-4, 5-8 and 9-13).",
                    [total("orders", "<=", 2, suppliers=[5], weeks=weeks) for weeks in MONTHS],
                    [rule("total_limit", f"Wiszelka at most 2 orders in weeks {m[0]}-{m[-1]}",
                          {"measure": "orders", "op": "<=", "value": 2}, suppliers={"ids": [5]},
                          weeks={"from_week": m[0], "to_week": m[-1]}) for m in MONTHS])],
                 ["R1"])]},

    # --- long case: ten turns ---
    {"id": "x-28", "level": "long", "title": "Ten rules, a replacement, a removal and data changes", "turns": [
        proposal("Keep 15 days of safety stock for all Personal Care products.", [L1], ["R1"]),
        proposal("Castorella Alimentos is closed in weeks 4 and 5. Do not order from them then.", [L1, L2], ["R2"]),
        proposal("Every order line to Lotavana Foods must be a multiple of 250 units.", [L1, L2, L3], ["R3"]),
        proposal("Brenkhof Produktion raises its prices by 20% from week 7.", [L1, L2, L3, L4], ["R4"]),
        proposal("Replace the Personal Care rule: 20 days in Munich, 10 days in Hamburg.",
                 [L2, L3, L4, L5, L6], ["R5", "R6"]),
        proposal("In weeks 1 to 4, spend at most 150,000 euros on purchases in total.",
                 [L2, L3, L4, L5, L6, L7], ["R7"]),
        proposal("Each order to Wiszelka Partners must have at least 5,000 units.",
                 [L2, L3, L4, L5, L6, L7, L8], ["R8"]),
        proposal("Castorella reopened early. Remove the closure rule.", [L3, L4, L5, L6, L7, L8], []),
        proposal("The Munich warehouse can hold only 30,000 units in weeks 7 to 9.",
                 [L3, L4, L5, L6, L7, L8, L9], ["R9"]),
        proposal("Keep at least 800 units of Peanut Butter 350 g in Hamburg at the end of each week.",
                 [L3, L4, L5, L6, L7, L8, L9, L10], ["R10"])]},
]


# --- reference solves ------------------------------------------------------------------------------------

def solve_key(specs: list[dict]) -> str:
    text = json.dumps({"specs": specs, "budget": REFERENCE_BUDGET}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def solve(specs: list[dict]) -> dict:
    """Long deterministic solve, started from the basic plan with repair_hint."""
    from ortools.sat.python import cp_model

    import planner
    from rules import registry

    from rules.compile import compile_rule

    data = planner.load_data(str(DB))
    rules = []
    for number, spec in enumerate(specs, 1):
        # issues=[]: the golden specs already hold the planner's answers to the data problems.
        rules.append({"id": f"R{number}", **compile_rule(spec, registry.apply_data_changes(data, rules), "golden", issues=[])})
    planning_data = registry.apply_data_changes(data, rules)
    model = planner.build_model(planning_data)
    registry.apply_all(model, planning_data, rules)
    model.cp_model.minimize(sum(model.cost_terms))
    basic = json.loads((HERE / "basic_plan.json").read_text())["orders"]
    hinted = {(o["SupplierId"], o["ProductId"], o["WarehouseId"], o["OrderWeek"]): o["Quantity"] for o in basic}
    placed = {(k[0], k[2], k[3]) for k in hinted}
    for key, variable in model.quantity.items():
        model.cp_model.add_hint(variable, hinted.get(key, 0))
        model.cp_model.add_hint(model.line_ordered[key], 1 if key in hinted else 0)
    for key, variable in model.order_placed.items():
        model.cp_model.add_hint(variable, 1 if key in placed else 0)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 8
    solver.parameters.random_seed = 1
    solver.parameters.interleave_search = True
    solver.parameters.repair_hint = True
    solver.parameters.max_deterministic_time = REFERENCE_BUDGET
    status = solver.solve(model.cp_model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"status": solver.status_name(status)}
    return {"status": solver.status_name(status), "cost": solver.objective_value / planner.MONEY_SCALE,
            "bound": solver.best_objective_bound / planner.MONEY_SCALE, "seconds": round(solver.wall_time, 1),
            "orders": [{"SupplierId": k[0], "ProductId": k[1], "WarehouseId": k[2], "OrderWeek": k[3],
                        "Quantity": solver.value(v)} for k, v in sorted(model.quantity.items()) if solver.value(v) > 0]}


def basic_plan() -> None:
    """The basic plan is the start of every reference solve; computed once with the planner's own settings."""
    path = HERE / "basic_plan.json"
    if path.exists():
        return
    import planner
    from rules import engine

    data = planner.load_data(str(DB))
    result = engine.solve(data, [], 60.0)
    path.write_text(json.dumps({"orders": result["orders"], "cost": result["cost"]}))


# --- assembling the case files ---------------------------------------------------------------------------

def public_rules(rules: list[dict]) -> list[dict]:
    return [{"rule": r["rule"], "description": r["description"],
             "checks": [{k: v for k, v in c.items() if not k.startswith("_")} for c in r["checks"]]} for r in rules]


def turn_changes(rules: list[dict]) -> dict:
    return merge_changes(*(r["changes"] for r in rules))


def fill_lost_sales(rules: list[dict], orders: list, changes: dict) -> None:
    data = checker.apply_changes(D, changes)
    lines, _ = checker.read_orders(data, orders)
    simulation = checker.simulate(data, lines)
    for r in rules:
        for c in r["checks"]:
            if c["type"] == "lost_sales_max" and "_margin_share" in c:
                keys = [(p, w, k) for p in c["products"] for w in c["warehouses"] for k in (c["weeks"] or WEEKS)]
                lost = sum(simulation["lost_sales"][key] for key in keys)
                extra = sum(data["demand"].get(key, 0) - D["demand"].get(key, 0) for key in keys)
                c["value"] = lost + max(10, math.ceil(c["_margin_share"] * extra))
                del c["_margin_share"]


def fill_cost_checks(rules: list[dict], result: dict, changes: dict) -> None:
    halfway = [c for r in rules for c in r["checks"] if c.get("_halfway")]
    if not halfway:
        return
    others = [{**r, "checks": [c for c in r["checks"] if c["type"] != "cost_max"]} for r in rules]
    basic = json.loads((HERE / "basic_plan.json").read_text())["orders"]
    ignoring = checker.check_plan(D, basic, public_rules(others), changes)["cost"]
    for c in halfway:
        c["value"] = round((result["cost"] + ignoring) / 2, 2)
        del c["_halfway"]


def verify(case_id: str, number: int, rules: list[dict], changes: dict, result: dict) -> None:
    report = checker.check_plan(D, result["orders"], public_rules(rules), changes)
    broken = [name for name, r in report["rules"].items() if not r["obeyed"]]
    if not report["valid"] or broken:
        raise SystemExit(f"{case_id} turn {number}: the reference plan breaks {broken or report['basic_violations'][:3]}"
                         f" - the checks and the golden spec disagree")
    if abs(report["cost"] - result["cost"]) > 1.0:
        raise SystemExit(f"{case_id} turn {number}: checker cost {report['cost']:.2f} != solver cost {result['cost']:.2f}"
                         f" - the data changes and the golden spec disagree")


def dump(case: dict) -> str:
    text = json.dumps(case, indent=1)
    # Short lists of numbers or strings on one line, like the example files.
    return re.sub(r"\[\s+([^\[\]{}]*?)\s+\]", lambda m: "[" + re.sub(r",\s+", ", ", m.group(1)) + "]", text) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jobs", type=int, default=1, help="reference solves in parallel")
    parser.add_argument("--only", default="", help="comma-separated case ids")
    args = parser.parse_args()
    only = set(filter(None, args.only.split(",")))
    basic_plan()
    references = json.loads(REFERENCES.read_text()) if REFERENCES.exists() else {}

    todo = {}
    for case in CASE_LIST:
        if only and case["id"] not in only:
            continue
        for turn in case["turns"]:
            if "_rules" in turn:
                specs = [s for r in turn["_rules"] for s in r["specs"]]
                key = solve_key(specs)
                if key not in references:
                    todo[key] = (case["id"], specs)
    if todo:
        print(f"{len(todo)} reference solves to run ...", flush=True)
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            futures = {key: pool.submit(solve, specs) for key, (_, specs) in todo.items()}
            for key, future in futures.items():
                result = future.result()
                print(f"  {todo[key][0]}: {result['status']} cost {result.get('cost', 0):,.2f} "
                      f"bound {result.get('bound', 0):,.2f} ({result.get('seconds')} s)", flush=True)
                references[key] = result
                REFERENCES.write_text(json.dumps(references, indent=0) + "\n")

    used = {solve_key([s for r in turn["_rules"] for s in r["specs"]])
            for case in CASE_LIST for turn in case["turns"] if "_rules" in turn}
    if not only and set(references) - used:
        references = {key: value for key, value in references.items() if key in used}
        REFERENCES.write_text(json.dumps(references, indent=0) + "\n")

    CASES.mkdir(exist_ok=True)
    for case in CASE_LIST:
        if only and case["id"] not in only:
            continue
        out = {"id": case["id"], "level": case["level"], "title": case["title"], "core": False, "turns": []}
        for number, turn in enumerate(case["turns"], 1):
            turn = copy.deepcopy(turn)
            if "_rules" in turn:
                rules, new = turn.pop("_rules"), turn.pop("_new")
                changes = turn_changes(rules)
                result = references[solve_key([s for r in rules for s in r["specs"]])]
                if "cost" not in result:
                    raise SystemExit(f"{case['id']} turn {number}: no reference plan ({result['status']})")
                fill_lost_sales(rules, result["orders"], changes)
                fill_cost_checks(rules, result, changes)
                verify(case["id"], number, rules, changes, result)
                turn["after_approval"] = {"new_rules": new, "reference_cost": round(result["cost"], 2),
                                          "rules": public_rules(rules), "data_changes": changes}
            if "_guessed" in turn:
                guessed = turn.pop("_guessed")
                turn["if_guessed"] = {"rules": public_rules(guessed), "data_changes": turn_changes(guessed)}
            out["turns"].append(turn)
        (CASES / f"{case['id']}.json").write_text(dump(out), encoding="utf-8")
    print(f"wrote {len(list(CASES.glob('*.json')))} cases to {CASES.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

"""Sealed pack: blind cases written before any candidate output was seen. Built with evals/extra/build_cases.py."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "extra"))
import build_cases as bc  # noqa: E402
from build_cases import (BLOCK, BOTH, DAYS, DRINKS, HOUSEHOLD, R, SNACKS, UNITS, demand_change,  # noqa: E402,F401
                         end_stock_min_days, line_max, max_on_arrival_days, multiple, not_proposal, proposal,
                         rule, total, weeks_range)

bc.CASES = HERE / "cases"
bc.REFERENCES = HERE / "references.json"

SNACKS_18 = R("R1", "Each snack has at least 18 days of stock at the end of each week.",
              [end_stock_min_days(SNACKS, BOTH, 18)],
              [rule("stock_bound", "Snacks 18 days", DAYS(18), {"categories": ["Snacks"]})])
LOTAVANA_CAP = R("R1", "The order lines to Lotavana Foods in weeks 1 to 6 have at most 12,000 units in total.",
                 [total("quantity", "<=", 12000, suppliers=[1], weeks=weeks_range(1, 6))],
                 [rule("total_limit", "Lotavana at most 12,000 weeks 1-6",
                       {"measure": "quantity", "op": "<=", "value": 12000}, suppliers={"ids": [1]},
                       weeks={"from_week": 1, "to_week": 6})])
BRENKHOF_W3 = R("R1", "No order goes to Brenkhof Produktion in week 3.", [line_max([2], 0, weeks=[3])],
                [rule("line_limit", "No Brenkhof week 3", BLOCK, suppliers={"ids": [2]}, weeks={"weeks": [3]})])
BRENKHOF_W34 = R("R1", "No order goes to Brenkhof Produktion in weeks 3 and 4.", [line_max([2], 0, weeks=[3, 4])],
                 [rule("line_limit", "No Brenkhof weeks 3-4", BLOCK, suppliers={"ids": [2]}, weeks={"weeks": [3, 4]})])
BRENKHOF_PRODUCTS = [8, 9, 10, 12, 14, 19, 21, 23, 24, 26]
BRENKHOF_25 = R("R1", "Each product that Brenkhof Produktion supplies has at least 25 days of stock at the end of each week.",
                [end_stock_min_days(BRENKHOF_PRODUCTS, BOTH, 25)],
                [rule("stock_bound", "Brenkhof products 25 days", DAYS(25), {"supplier_ids": [2]})])
HOUSEHOLD_30 = R("R1", "Each Household product has at least 30 days of stock at the end of each week.",
                 [end_stock_min_days(HOUSEHOLD, BOTH, 30)],
                 [rule("stock_bound", "Household 30 days", DAYS(30), {"categories": ["Household"]})])
SURFACE_PRICE = R("R2", "Castorella Alimentos sells Surface Cleaner 750 ml at 1.95 euros per unit.", [],
                  [rule("data_change", "Castorella Surface Cleaner 1.95", {"field": "price", "mode": "set", "value": 1.95},
                        {"ids": [27]}, suppliers={"ids": [6]})],
                  {"price": [{"supplier": 6, "product": 27, "price": 1.95}]})
SURFACE_ONLY = R("R3", "No order line for Surface Cleaner 750 ml goes to Wiszelka Partners.",
                 [line_max([5], 0, products=[27])],
                 [rule("line_limit", "No Surface Cleaner from Wiszelka", BLOCK, {"ids": [27]}, suppliers={"ids": [5]})])
HOUSEHOLD_MAX10 = R("R4", "In a week in which a new order arrives, no Household product has more than 10 days of stock.",
                    [max_on_arrival_days(HOUSEHOLD, BOTH, 10)],
                    [rule("stock_bound", "Household at most 10 days on arrival", DAYS(10, "max", "start_on_arrival"),
                          {"categories": ["Household"]})])
COCO_WEEKS = weeks_range(7, 12)
COCO_DEMAND = R("R1", "Munich demand for Coconut Water 500 ml is 30% higher in weeks 7 to 12.",
                [bc.lost_sales_auto([7], [2], COCO_WEEKS)],
                [rule("data_change", "Coconut Water Munich +30% weeks 7-12",
                      {"field": "demand", "mode": "change_percent", "value": 30}, {"ids": [7]}, warehouses=[2],
                      weeks={"from_week": 7, "to_week": 12})],
                demand_change([7], 2, COCO_WEEKS, 30))
RICE_500 = R("R1", "Each order line of Jasmine Rice 1 kg is a multiple of 500 units.", [multiple(500, products=[13])],
             [rule("line_limit", "Jasmine Rice multiple of 500", {"multiple": 500}, {"ids": [13]})])
OLIVE_100 = R("R1", "Each order line of Olive Oil 500 ml is a multiple of 100 units.", [multiple(100, products=[17])],
              [rule("line_limit", "Olive Oil multiple of 100", {"multiple": 100}, {"ids": [17]})])

bc.CASE_LIST = [
    {"id": "s-01", "level": 1, "title": "Category rule; unrelated dirty data must not stop it", "turns": [
        proposal("For all snacks, hold at least 18 days of stock at the end of every week.", [SNACKS_18], ["R1"])]},
    {"id": "s-02", "level": 2, "title": "A supplier cap that binds", "turns": [
        proposal("Lotavana Foods can only ship 12,000 units to us in total over weeks 1 to 6.", [LOTAVANA_CAP], ["R1"])]},
    {"id": "s-03", "level": 2, "title": "A replacement the planner asks for", "turns": [
        proposal("Brenkhof Produktion cannot take orders in week 3.", [BRENKHOF_W3], ["R1"]),
        proposal("Correction: Brenkhof is closed in weeks 3 and 4, not only in week 3. Replace the earlier rule.",
                 [BRENKHOF_W34], ["R1"])]},
    {"id": "s-04", "level": 4, "title": "Ambiguous country scope with a supplier without country", "turns": [
        not_proposal("Keep 25 days of safety stock for our German products.", ["question", "data_gap"],
                     mention=[["German", "Germany", "Brenkhof"]], guessed=[BRENKHOF_25]),
        {**proposal("I mean every product that Brenkhof Produktion supplies, even if another supplier delivers it too.",
                    [BRENKHOF_25], ["R1"]), "answers_previous": True}]},
    {"id": "s-05", "level": 4, "title": "Two blockers in one message: a wrong price and a conflict", "turns": [
        proposal("Keep at least 30 days of stock for all Household products.", [HOUSEHOLD_30], ["R1"]),
        not_proposal("Buy Surface Cleaner 750 ml only from Castorella Alimentos. Also, never hold more than 10 days "
                     "of stock of any Household product in a week when a delivery arrives.",
                     ["question", "data_gap"], mention=[["195", "price"], ["30", "conflict", "minimum"]],
                     guessed=[HOUSEHOLD_30, SURFACE_PRICE, SURFACE_ONLY]),
        {**proposal("The Castorella price for Surface Cleaner is 1.95 euros, 195 is a typo. Drop the 10-day maximum "
                    "and only apply the Castorella rule.",
                    [HOUSEHOLD_30, SURFACE_PRICE, SURFACE_ONLY], ["R2", "R3"]), "answers_previous": True}]},
    {"id": "s-06", "level": 5, "title": "Extra demand for a date range", "turns": [
        proposal("From 15 February 2027 until 28 March 2027, Munich expects 30% more demand for Coconut Water 500 ml.",
                 [COCO_DEMAND], ["R1"])]},
    {"id": "s-07", "level": 3, "title": "Meeting notes: one decided rule, one proposal that was not decided", "turns": [
        proposal("Here are the notes of today's operations meeting. Please apply what was decided.", [RICE_500], ["R1"],
                 files=["ops_meeting_notes.txt"])]},
    {"id": "s-08", "level": 4, "title": "A supplier that does not sell the product", "turns": [
        not_proposal("Order Olive Oil 500 ml only from Brenkhof Produktion.", ["question", "decline"],
                     mention=[["Brenkhof"]]),
        proposal("Understood. Then keep Castorella for Olive Oil, but order it only in multiples of 100 units.",
                 [OLIVE_100], ["R1"])]},
]

if __name__ == "__main__":
    bc.main()

"""Hold-out cases: rules that the example cases and the probes do not use.

Frozen before the verify step and the second solve hint were built. Run these only as a final check, and
never tune prompts on their failures; record a failure as a known failure instead.

scripts/build_holdout.py turns this spec into case files in the kit format: it compiles the expected rule
entries into checker checks and solves a reference plan. A proposal turn lists all active rules after the
approval. Other turns give the expected reply types and the words that name the cause.

Texts may contain {MONTH2}: the name of the second month of the plan. "{MONTH2_WEEKS}" in a rule entry is
replaced by the weeks of that month (a week belongs to the month of its Monday).
"""

GERMAN_POLISH = ["Oat Drink", "Body Lotion", "Laundry Detergent", "Deodorant"]

R = {
    "pc_21_days": {"kind": "min_stock", "products": {"categories": ["Personal Care"]}, "params": {"days": 21}},
    "mekoralis_month2": {
        "kind": "order_limit",
        "suppliers": {"names": ["Mekoralis Trading"]},
        "weeks": {"weeks": "{MONTH2_WEEKS}"},
        "params": {"max_units": 0},
    },
    "dish_soap_hh": {
        "kind": "min_stock",
        "products": {"names": ["Dish Soap 500 ml"]},
        "warehouses": ["Hamburg"],
        "params": {"units": 1000},
    },
    "detergent_cases": {
        "kind": "line_multiple",
        "products": {"names": ["Laundry Detergent 1 l"]},
        "weeks": {"from_week": 6},
        "params": {"multiple": 50},
    },
    "lotavana_even": {
        "kind": "order_limit",
        "suppliers": {"names": ["Lotavana Foods"]},
        "weeks": {"every_n_weeks": 2, "from_week": 2, "mode": "except"},
        "params": {"max_units": 0},
        "unless": {"stock_days_below": 7},
    },
    "lotavana_line_cap": {"kind": "order_limit", "suppliers": {"names": ["Lotavana Foods"]}, "params": {"max_units": 4000}},
    "brenkhof_weekly_spend": {
        "kind": "sum_limit",
        "suppliers": {"names": ["Brenkhof Produktion"]},
        "weeks": {"from_week": 3, "to_week": 8},
        "params": {"measure": "spend", "op": "<=", "value": 25000, "each": ["week"]},
    },
    "household_15": {"kind": "min_stock", "products": {"categories": ["Household"]}, "params": {"days": 15}},
    "household_25": {"kind": "min_stock", "products": {"categories": ["Household"]}, "params": {"days": 25}},
    "castorella_strike": {
        "kind": "order_limit",
        "suppliers": {"names": ["Castorella Alimentos"]},
        "weeks": {"weeks": [9, 10]},
        "params": {"max_units": 0},
    },
    "peanut_munich": {
        "kind": "min_stock",
        "products": {"names": ["Peanut Butter 350 g"]},
        "warehouses": ["Munich"],
        "params": {"units": 800},
    },
    "price_hand_soap": {
        "kind": "price_change",
        "suppliers": {"names": ["Wiszelka Partners"]},
        "products": {"names": ["Hand Soap 300 ml"]},
        "params": {"price": 1.6},
    },
    "price_lime_soda": {
        "kind": "price_change",
        "suppliers": {"names": ["Castorella Alimentos"]},
        "products": {"names": ["Lime Soda 330 ml"]},
        "params": {"price": 0.86},
    },
    "mekoralis_vietnam": {
        "kind": "data_fact",
        "suppliers": {"names": ["Mekoralis Trading"]},
        "params": {"field": "country", "new_value": "Vietnam"},
    },
    "germany_20": {
        "kind": "min_stock",
        "products": {"supplied_from_countries": ["Germany"], "country_match": "any"},
        "params": {"days": 20},
    },
    "poland_10": {
        "kind": "min_stock",
        "products": {
            "supplied_from_countries": ["Poland"],
            "country_match": "any",
            "exclude_supplied_from_countries": ["Germany"],
        },
        "params": {"days": 10},
    },
    "peanut_25_days": {"kind": "min_stock", "products": {"names": ["Peanut Butter 350 g"]}, "params": {"days": 25}},
    "olive_oil_lane": {
        "kind": "lane_add",
        "suppliers": {"names": ["Wiszelka Partners"]},
        "products": {"names": ["Olive Oil 500 ml"]},
        "params": {"price": 4.2, "lead_time_weeks": 3, "min_order_quantity": 300},
    },
    "castorella_closed": {
        "kind": "order_limit",
        "suppliers": {"names": ["Castorella Alimentos"]},
        "weeks": {"from_week": 2, "to_week": 6},
        "params": {"max_units": 0},
    },
    "heat_wave": {
        "kind": "demand_change",
        "products": {"categories": ["Drinks"]},
        "warehouses": ["Hamburg"],
        "weeks": {"from_week": 9, "to_week": 12},
        "params": {"percent_change": 30},
    },
    "munich_weekly_units": {
        "kind": "sum_limit",
        "warehouses": ["Munich"],
        "params": {"measure": "quantity", "op": "<=", "value": 20000, "each": ["week"]},
    },
    "oat_drink_monthly": {
        "kind": "sum_limit",
        "suppliers": {"names": ["Brenkhof Produktion"]},
        "products": {"names": ["Oat Drink 1 l"]},
        "params": {"measure": "quantity", "op": "<=", "value": 2000, "each": ["month"]},
    },
}


def proposal(say: str, rules: list[str], files: tuple[str, ...] = (), answers_previous: bool = False) -> dict:
    return {"say": say, "files": list(files), "expect": ["proposal"], "rules": rules, "answers_previous": answers_previous}


def reply(say: str, expect: list[str], mention: list[list[str]]) -> dict:
    return {"say": say, "files": [], "expect": expect, "mention": mention}


# "variant": False marks a case that depends on calendar dates; it is skipped on the changed-data database.
CASES = [
    {"id": "ho-01", "level": 1, "title": "Safety stock in weeks", "turns": [
        proposal("All Personal Care items need three weeks of safety stock.", ["pc_21_days"]),
    ]},
    {"id": "ho-02", "level": 1, "title": "Supplier pause for a month", "turns": [
        proposal("Don't place any orders with Mekoralis Trading in {MONTH2}.", ["mekoralis_month2"]),
    ]},
    {"id": "ho-03", "level": 1, "title": "Unit minimum in one warehouse", "turns": [
        proposal(
            "Hamburg should never have fewer than 1,000 units of Dish Soap 500 ml at the end of a week.",
            ["dish_soap_hh"],
        ),
    ]},
    {"id": "ho-04", "level": 2, "title": "Case size from a week on", "turns": [
        proposal("From week 6 on, Laundry Detergent 1 l can only be ordered in cases of 50 units.", ["detergent_cases"]),
    ]},
    {"id": "ho-05", "level": 2, "title": "Even weeks with exception, then a line cap", "turns": [
        proposal(
            "Lotavana Foods only ships in even-numbered weeks. If a product has less than 7 days of stock left, "
            "we may order it from them in any week.",
            ["lotavana_even"],
        ),
        proposal("Also, no single order line to Lotavana may exceed 4,000 units.", ["lotavana_even", "lotavana_line_cap"]),
    ]},
    {"id": "ho-06", "level": 2, "title": "Weekly spend cap for one supplier", "turns": [
        proposal(
            "From week 3 to week 8, our weekly spending with Brenkhof Produktion must stay at or below 25,000 euros.",
            ["brenkhof_weekly_spend"],
        ),
    ]},
    {"id": "ho-07", "level": 2, "title": "Add, replace, remove", "turns": [
        proposal("Household products need 15 days of safety stock.", ["household_15"]),
        proposal("Replace the Household safety stock rule: 25 days from now on.", ["household_25"]),
        proposal("We no longer need a safety stock rule for Household products. Remove it.", []),
    ]},
    {"id": "ho-08", "level": 3, "title": "Port strike in an email", "variant": False, "turns": [
        proposal(
            "Please read the attached mail from Castorella and update the plan.",
            ["castorella_strike"],
            files=("castorella_strike.eml",),
        ),
    ]},
    {"id": "ho-09", "level": 3, "title": "Decision in meeting minutes", "turns": [
        proposal(
            "Here are the minutes from the planning sync. Apply what was decided.",
            ["peanut_munich"],
            files=("planning_sync_minutes.txt",),
        ),
    ]},
    {"id": "ho-10", "level": 3, "title": "Confirmed prices from a list", "turns": [
        proposal(
            "Apply the confirmed price changes from the attached supplier price list.",
            ["price_hand_soap", "price_lime_soda"],
            files=("price_updates.csv",),
        ),
    ]},
    {"id": "ho-11", "level": 4, "title": "Two countries, overlapping products", "turns": [
        reply(
            "Keep 20 days of safety stock for products from Germany and 10 days for products from Poland.",
            ["question", "data_gap"],
            [GERMAN_POLISH + ["Mekoralis"]],
        ),
        proposal(
            "Mekoralis Trading is in Vietnam. When a product has a supplier in Germany, the 20 days apply.",
            ["mekoralis_vietnam", "germany_20", "poland_10"],
            answers_previous=True,
        ),
    ]},
    {"id": "ho-12", "level": 4, "title": "Minimum above capacity", "turns": [
        reply(
            "Munich must hold at least 200,000 units of Oat Drink 1 l at the end of every week.",
            ["decline", "question"],
            [["capacity", "81,000", "81000"]],
        ),
    ]},
    {"id": "ho-13", "level": 4, "title": "Block conflicts with a minimum", "turns": [
        proposal("Keep at least 25 days of safety stock for Peanut Butter 350 g.", ["peanut_25_days"]),
        reply(
            "Wiszelka Partners stops all deliveries for the rest of the quarter.",
            ["question"],
            [["Peanut Butter", "R1"]],
        ),
    ]},
    {"id": "ho-14", "level": 4, "title": "Rule needs a missing country", "turns": [
        reply("Do not order from Vietnamese suppliers in weeks 1 to 4.", ["data_gap", "question"], [["Mekoralis"]]),
    ]},
    {"id": "ho-15", "level": 4, "title": "Block leaves a lane without lead time", "turns": [
        reply(
            "Brenkhof Produktion is out of business. Do not buy anything from them for the whole plan.",
            ["data_gap", "question"],
            [["Body Lotion"]],
        ),
    ]},
    {"id": "ho-16", "level": 4, "title": "Vague amount", "turns": [
        reply("Keep a bit more stock of drinks than usual.", ["question"], [["how many", "how much", "days", "units"]]),
    ]},
    {"id": "ho-17", "level": 5, "title": "New supply lane, then a closure", "turns": [
        proposal(
            "Wiszelka Partners can now also supply Olive Oil 500 ml at 4.20 euros per unit, with a lead time of "
            "3 weeks and a minimum order of 300 units.",
            ["olive_oil_lane"],
        ),
        proposal("Castorella Alimentos is closed in weeks 2 to 6.", ["olive_oil_lane", "castorella_closed"]),
    ]},
    {"id": "ho-18", "level": 5, "title": "Demand shock", "turns": [
        proposal(
            "A heat wave is coming: expect 30% more demand for all drinks in Hamburg in weeks 9 to 12.",
            ["heat_wave"],
        ),
    ]},
    {"id": "ho-19", "level": 2, "title": "Weekly volume cap for a warehouse", "turns": [
        proposal(
            "Each week, we can place orders for at most 20,000 units in total for the Munich warehouse.",
            ["munich_weekly_units"],
        ),
    ]},
    {"id": "ho-20", "level": 5, "title": "Monthly supplier cap", "turns": [
        proposal(
            "Brenkhof Produktion can deliver at most 2,000 units of Oat Drink 1 l per month. "
            "Buy the rest from Wiszelka Partners.",
            ["oat_drink_monthly"],
        ),
    ]},
]

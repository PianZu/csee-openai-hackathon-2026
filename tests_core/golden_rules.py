"""Hand-written rule entries for every turn of the example cases.

Each turn maps the case's rule names (R1, R2, ...) to the rule entry that the language
layer should produce. The golden tests compile these and compare the checks with the case.
"""

PANTRY_NAMES = ["Jasmine Rice 1 kg", "Red Curry Paste 200 g"]

R = {
    "ex01_R1": {"kind": "min_stock", "products": {"categories": ["Drinks"]}, "params": {"days": 30}},
    "ex02_R1": {
        "kind": "order_limit",
        "suppliers": {"names": ["Wiszelka Partners"]},
        "weeks": {"from_week": 4, "to_week": 6},
        "params": {"max_units": 0},
    },
    "ex03_R1": {"kind": "min_stock", "products": {"names": ["Olive Oil 500 ml"]}, "params": {"units": 500}},
    "ex04_R1": {
        "kind": "order_limit",
        "suppliers": {"names": ["Brenkhof Produktion"]},
        "weeks": {"every_n_weeks": 2, "from_week": 1, "mode": "except"},
        "params": {"max_units": 0},
        "unless": {"stock_days_below": 10},
    },
    "ex05_R1": {
        "kind": "min_stock",
        "products": {"categories": ["Snacks"]},
        "warehouses": ["Hamburg"],
        "params": {"days": 25},
    },
    "ex05_R2": {
        "kind": "min_stock",
        "products": {"categories": ["Snacks"]},
        "warehouses": ["Munich"],
        "params": {"days": 15},
    },
    "ex05_R3": {
        "kind": "min_stock",
        "products": {"categories": ["Snacks"]},
        "weeks": {"from_week": 8},
        "params": {"days": 35},
    },
    "ex06_R1": {
        "kind": "sum_limit",
        "products": {"all": True, "exclude_categories": ["Drinks"]},
        "weeks": {"from_week": 1, "to_week": 4},
        "params": {"measure": "spend", "op": "<=", "value": 90000},
    },
    "ex07_R1": {
        "kind": "order_limit",
        "suppliers": {"names": ["Castorella Alimentos"]},
        "weeks": {"from_week": 2, "to_week": 4},
        "params": {"max_units": 0},
    },
    "ex07_R2": {
        "kind": "order_limit",
        "suppliers": {"names": ["Castorella Alimentos"]},
        "weeks": {"from_week": 6, "to_week": 8},
        "params": {"max_units": 0},
    },
    "ex08_R1": {
        "kind": "order_limit",
        "suppliers": {"names": ["Brenkhof Produktion"]},
        "weeks": {"from_date": "2027-01-25", "to_date": "2027-02-07"},
        "params": {"max_units": 0},
    },
    "ex09_R1": {"kind": "min_stock", "products": {"categories": ["Pantry"]}, "params": {"days": 28}},
    "ex10_R1": {"kind": "line_multiple", "suppliers": {"names": ["Siamelle Naturals"]}, "params": {"multiple": 600}},
    "ex11_fact_mekoralis": {
        "kind": "data_fact",
        "suppliers": {"names": ["Mekoralis Trading"]},
        "params": {"field": "country", "new_value": "Vietnam"},
    },
    "ex11_fact_siamelle": {
        "kind": "data_fact",
        "suppliers": {"names": ["Siamelle Naturals"]},
        "params": {"field": "country", "new_value": "Thailand"},
    },
    "ex11_R1": {
        "kind": "min_stock",
        "products": {"supplied_from_countries": ["Thailand"], "country_match": "any"},
        "params": {"days": 45},
    },
    "ex11_R2": {
        "kind": "min_stock",
        "products": {"all": True, "exclude_supplied_from_countries": ["Thailand"]},
        "params": {"days": 20},
    },
    "ex12_R1": {"kind": "min_stock", "products": {"categories": ["Snacks"]}, "params": {"days": 45}},
    "ex12_R2_all": {"kind": "max_stock_on_arrival", "products": {"all": True}, "params": {"days": 30}},
    "ex12_R2": {
        "kind": "max_stock_on_arrival",
        "products": {"all": True, "exclude_categories": ["Snacks"]},
        "params": {"days": 30},
    },
    "ex13_R0": {"kind": "min_stock", "products": {"all": True}, "params": {"days": 90}},
    "ex13_R1": {"kind": "min_stock", "products": {"all": True}, "params": {"days": 25}},
    "ex14_R1": {
        "kind": "sum_limit",
        "suppliers": {"names": ["Lotavana Foods"]},
        "products": {"name_contains": ["coconut"]},
        "params": {"measure": "quantity", "op": "<=", "value": 3000},
    },
    "ex15_R1": {
        "kind": "capacity_change",
        "warehouses": ["Hamburg"],
        "weeks": {"from_week": 7, "to_week": 10},
        "params": {"percent_of": 40},
    },
    "ex16_R1": {"kind": "min_stock", "products": {"names": PANTRY_NAMES}, "params": {"days": 20}},
    "ex16_R2": {
        "kind": "order_limit",
        "suppliers": {"names": ["Siamelle Naturals"]},
        "weeks": {"weeks": [3, 4, 5]},
        "params": {"max_units": 0},
    },
    "ex16_R3": {"kind": "line_multiple", "suppliers": {"names": ["Wiszelka Partners"]}, "params": {"multiple": 100}},
    "ex16_R4": {
        "kind": "sum_limit",
        "products": {"all": True, "exclude_categories": ["Personal Care"]},
        "weeks": {"from_week": 1, "to_week": 6},
        "params": {"measure": "spend", "op": "<=", "value": 110000},
    },
    "ex16_R5": {
        "kind": "min_stock",
        "products": {"names": PANTRY_NAMES},
        "warehouses": ["Hamburg"],
        "params": {"days": 30},
    },
    "ex16_R6": {
        "kind": "order_limit",
        "suppliers": {"names": ["Castorella Alimentos"]},
        "weeks": {"weeks": [1, 3, 5, 7, 9, 11], "mode": "except"},
        "params": {"max_units": 0},
        "unless": {"stock_days_below": 5},
    },
    "ex16_R7": {"kind": "max_stock_on_arrival", "products": {"categories": ["Household"]}, "params": {"days": 28}},
    "ex16_R8": {
        "kind": "sum_limit",
        "suppliers": {"names": ["Lotavana Foods"]},
        "products": {"categories": ["Pantry"]},
        "params": {"measure": "quantity", "op": "<=", "value": 5000},
    },
    "ex16_R9": {
        "kind": "min_stock",
        "products": {"names": ["Ginger Shot 60 ml"]},
        "warehouses": ["Munich"],
        "params": {"units": 300},
    },
    "ex17_R1": {
        "kind": "min_stock",
        "products": {"names": ["Oat Drink 1 l"]},
        "warehouses": ["Hamburg"],
        "params": {"units": 600},
    },
    "ex17_R2": {
        "kind": "min_stock",
        "products": {"names": ["Oat Drink 1 l"]},
        "warehouses": ["Munich"],
        "params": {"units": 400},
    },
    "ex17_R3": {
        "kind": "min_stock",
        "products": {"names": ["Toothpaste 75 ml"]},
        "warehouses": ["Munich"],
        "params": {"units": 250},
    },
}


def _turn(**mapping: str) -> dict[str, dict]:
    return {case_rule: R[key] for case_rule, key in mapping.items()}


# case id -> one entry per turn: {case rule name: rule entry} for turns with after_approval, else None.
# Extra rules that have no checks of their own (data facts) use names that start with "_".
GOLDEN: dict[str, list[dict[str, dict] | None]] = {
    "ex-01": [_turn(R1="ex01_R1")],
    "ex-02": [_turn(R1="ex02_R1")],
    "ex-03": [_turn(R1="ex03_R1")],
    "ex-04": [_turn(R1="ex04_R1")],
    "ex-05": [_turn(R1="ex05_R1", R2="ex05_R2"), _turn(R1="ex05_R1", R2="ex05_R2", R3="ex05_R3")],
    "ex-06": [_turn(R1="ex06_R1")],
    "ex-07": [_turn(R1="ex07_R1"), _turn(R2="ex07_R2"), {}],
    "ex-08": [_turn(R1="ex08_R1")],
    "ex-09": [_turn(R1="ex09_R1")],
    "ex-10": [_turn(R1="ex10_R1")],
    "ex-11": [
        None,
        _turn(_F1="ex11_fact_mekoralis", _F2="ex11_fact_siamelle", R1="ex11_R1", R2="ex11_R2"),
    ],
    "ex-12": [_turn(R1="ex12_R1"), None, _turn(R1="ex12_R1", R2="ex12_R2")],
    "ex-13": [None, _turn(R1="ex13_R1")],
    "ex-14": [_turn(R1="ex14_R1")],
    "ex-15": [_turn(R1="ex15_R1")],
    "ex-16": [
        _turn(R1="ex16_R1"),
        _turn(R1="ex16_R1", R2="ex16_R2"),
        _turn(R1="ex16_R1", R2="ex16_R2", R3="ex16_R3"),
        _turn(R1="ex16_R1", R2="ex16_R2", R3="ex16_R3", R4="ex16_R4"),
        _turn(R2="ex16_R2", R3="ex16_R3", R4="ex16_R4", R5="ex16_R5"),
        _turn(R2="ex16_R2", R3="ex16_R3", R4="ex16_R4", R5="ex16_R5", R6="ex16_R6"),
        _turn(R2="ex16_R2", R3="ex16_R3", R4="ex16_R4", R5="ex16_R5", R6="ex16_R6", R7="ex16_R7"),
        _turn(R2="ex16_R2", R3="ex16_R3", R4="ex16_R4", R5="ex16_R5", R6="ex16_R6", R7="ex16_R7", R8="ex16_R8"),
        _turn(R3="ex16_R3", R4="ex16_R4", R5="ex16_R5", R6="ex16_R6", R7="ex16_R7", R8="ex16_R8"),
        _turn(R3="ex16_R3", R4="ex16_R4", R5="ex16_R5", R6="ex16_R6", R7="ex16_R7", R8="ex16_R8", R9="ex16_R9"),
    ],
    "ex-17": [_turn(R1="ex17_R1", R2="ex17_R2", R3="ex17_R3")],
}

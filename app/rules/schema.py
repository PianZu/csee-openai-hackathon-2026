"""The rule format: rules are data.

A rule is a ``kind`` plus general parts that combine freely: which products, suppliers,
warehouses and weeks it covers, its values (``params``), and an optional exception
(``unless``). Names stay human-readable; ``app.rules.resolve`` maps them to IDs at compile
time, so the same rule and the same data always give the same checks.
"""

from typing import Literal

import pydantic


class _Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


class ProductSelector(_Strict):
    """Which products a rule covers. Filled lists are combined with OR, then exclusions apply."""

    all: bool = pydantic.Field(False, description="True when the rule covers every product.")
    names: list[str] = pydantic.Field(default_factory=list, description="Product names as written.")
    categories: list[str] = pydantic.Field(default_factory=list, description="Product categories.")
    name_contains: list[str] = pydantic.Field(
        default_factory=list,
        description="Words that a product name contains, for groups the data does not name (e.g. 'vanilla').",
    )
    supplied_by: list[str] = pydantic.Field(
        default_factory=list, description="Supplier names: products that these suppliers deliver."
    )
    supplied_from_countries: list[str] = pydantic.Field(
        default_factory=list, description="Countries: products with a supplier in one of these countries."
    )
    country_match: Literal["any", "all"] | None = pydantic.Field(
        None,
        description=(
            "Only with supplied_from_countries: 'any' if the planner said a product counts when at least one "
            "supplier is there, 'all' if every supplier must be there, null if the planner did not say."
        ),
    )
    exclude_names: list[str] = pydantic.Field(default_factory=list)
    exclude_categories: list[str] = pydantic.Field(default_factory=list)
    exclude_name_contains: list[str] = pydantic.Field(default_factory=list)
    exclude_supplied_from_countries: list[str] = pydantic.Field(default_factory=list)

    def is_empty(self) -> bool:
        return not (
            self.all
            or self.names
            or self.categories
            or self.name_contains
            or self.supplied_by
            or self.supplied_from_countries
        )


class SupplierSelector(_Strict):
    """Which suppliers a rule covers. Empty means: all suppliers."""

    names: list[str] = pydantic.Field(default_factory=list)
    countries: list[str] = pydantic.Field(default_factory=list)
    exclude_names: list[str] = pydantic.Field(
        default_factory=list, description="All suppliers except these (e.g. 'buy only from X' blocks all others)."
    )

    def is_empty(self) -> bool:
        return not (self.names or self.countries or self.exclude_names)


class WeekSpec(_Strict):
    """Which plan weeks (1 = first week) a rule covers. Empty means: all weeks."""

    weeks: list[int] = pydantic.Field(default_factory=list, description="Explicit week numbers.")
    from_week: int | None = None
    to_week: int | None = None
    from_date: str | None = pydantic.Field(None, description="ISO date; converted to the week that contains it.")
    to_date: str | None = pydantic.Field(None, description="ISO date; converted to the week that contains it.")
    every_n_weeks: int | None = pydantic.Field(
        None, description="A rhythm: every n-th week, starting at from_week (default week 1)."
    )
    mode: Literal["in", "except"] = pydantic.Field(
        "in",
        description=(
            "'in': the rule applies in these weeks. 'except': the rule applies in all other weeks "
            "(e.g. 'order only in weeks 1, 3, 5' blocks the other weeks)."
        ),
    )

    def is_empty(self) -> bool:
        return not (
            self.weeks or self.from_week or self.to_week or self.from_date or self.to_date or self.every_n_weeks
        )


class Unless(_Strict):
    """An exception that lifts an order limit for a line when the product runs low."""

    stock_days_below: float | None = pydantic.Field(
        None, description="The limit does not apply when the start stock is below this many days of demand."
    )
    stock_units_below: int | None = None


class Params(_Strict):
    """The values of a rule. Each kind uses some of them; see the kind registry."""

    days: float | None = None
    days_from: Literal["shelf_life"] | None = pydantic.Field(
        None, description="Take the number of days from each product's shelf life instead of 'days'."
    )
    units: int | None = None
    at: Literal["end", "start"] | None = pydantic.Field(None, description="Stock measured at week end or start.")
    max_units: int | None = pydantic.Field(None, description="Largest order line; 0 blocks orders.")
    measure: Literal["quantity", "spend", "orders"] | None = None
    op: Literal["<=", ">="] | None = None
    value: float | None = None
    penalty: float | None = pydantic.Field(None, description="Cost per unit above a soft limit; null = hard limit.")
    each: list[Literal["week", "month", "supplier", "product", "warehouse"]] = pydantic.Field(
        default_factory=list,
        description="The limit holds separately for each week / month / supplier / product / warehouse "
        "(one limit per group). Empty = one limit for all selected lines together.",
    )
    multiple: int | None = None
    amount: float | None = pydantic.Field(None, description="Extra cost in euros.")
    per: Literal["order", "line", "unit"] | None = None
    price: float | None = None
    percent_change: float | None = pydantic.Field(
        None, description="Relative change of the current value: 10 for +10 %, -25 for -25 %."
    )
    percent_of: float | None = pydantic.Field(
        None, description="New value as a share of the current value: 40 for 'only 40 % available'."
    )
    lead_time_weeks: int | None = None
    min_order_quantity: int | None = None
    quantity: int | None = None
    capacity: int | None = None
    field: str | None = pydantic.Field(None, description="For data facts: the field that is corrected.")
    new_value: str | None = pydantic.Field(None, description="For data facts: the correct value.")


# Public vocabulary for the current JSON and structured-output contracts.
# Registering an internal compiler does not add a kind here.
KindName = Literal[
    "min_stock",
    "max_stock_on_arrival",
    "order_limit",
    "sum_limit",
    "order_size_min",
    "line_multiple",
    "lost_sales_max",
    "stock_value_max",
    "warehouse_stock_min",
    "total_cost_max",
    "extra_cost",
    "lane_add",
    "price_change",
    "lead_time_change",
    "moq_change",
    "demand_change",
    "capacity_change",
    "data_fact",
]


class Rule(_Strict):
    """One rule entry. One entry holds one value for one scope."""

    kind: KindName
    description: str = ""
    products: ProductSelector = pydantic.Field(default_factory=ProductSelector)
    suppliers: SupplierSelector = pydantic.Field(default_factory=SupplierSelector)
    warehouses: list[str] = pydantic.Field(default_factory=list, description="Warehouse names; empty = all.")
    weeks: WeekSpec = pydantic.Field(default_factory=WeekSpec)
    params: Params = pydantic.Field(default_factory=Params)
    unless: Unless = pydantic.Field(default_factory=Unless)


class StoredRule(_Strict):
    """An active rule with its lifecycle data."""

    id: str
    rule: Rule
    source_quote: str = ""
    source: str = ""
    approved_turn: int = 0

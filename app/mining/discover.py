"""Find the rules that planners follow but never wrote down (bonus track A).

The finder only counts: no language model, so the same log always gives the same findings. Each
detector looks for one general kind of habit and turns it into an ordinary rule entry of
``app/rules`` with its evidence (rows for, rows against, years, comments). Changes that do not
form a pattern are listed as one-offs with the reason. Nothing here activates a rule: a finding
is at most a proposal that the planner approves or rejects.

Detectors:

- rounding: a supplier's order lines always end on a multiple of N (``line_multiple``)
- pause: a supplier's suggestions are always rejected around the same date (``order_limit``, 0 units)
- seasonal: a category is always raised or cut by about the same share in some months (``demand_change``)
- cap: order lines of one scope are always cut back to the same largest quantity (``order_limit``)
"""

import calendar
import collections
import dataclasses
import datetime
import re
import statistics
from pathlib import Path
from typing import Literal

import pydantic

from app.mining import log as mining_log
from app.mining.log import Row
from app.rules import schema


@dataclasses.dataclass(frozen=True)
class Thresholds:
    """When a habit counts as a pattern. Below these values it stays a one-off."""

    min_support: int = 5
    min_years: int = 2
    min_share: float = 0.9
    min_change: float = 0.10
    multiples: tuple[int, ...] = (1000, 500, 250, 200, 100)
    pause_gap_days: int = 21


class Evidence(pydantic.BaseModel):
    """The rows behind a finding, counted, with when the habit was seen.

    ``stopped`` is True when the newest supporting row is in an earlier year than the newest row
    of the finding's scope (supporting and contradicting rows together): in that year the planner
    had the chance to follow the habit and did not, not once. Only the finding's own rows count,
    never the end of the whole log, so a break in August is not called stopped because the log
    ends in May. A habit with no contradicting row can never be stopped.
    """

    support: int = pydantic.Field(description="Rows that follow the pattern.")
    against: int = pydantic.Field(description="Rows in the same scope that do not follow it.")
    share: float
    years: list[int]
    support_rows: list[int]
    against_rows: list[int]
    comments: dict[str, int] = pydantic.Field(description="Planner comments on the supporting rows.")
    summary: str
    first_seen: str | None = pydantic.Field(None, description="ISO date of the earliest supporting row.")
    last_seen: str | None = pydantic.Field(None, description="ISO date of the latest supporting row.")
    stopped: bool = pydantic.Field(
        False, description="The scope has rows in a later year than the last supporting row: the habit was dropped."
    )


class Discovery(pydantic.BaseModel):
    id: str
    pattern: Literal["rounding", "pause", "seasonal", "cap"]
    title: str
    rule: schema.Rule
    evidence: Evidence
    affects_plan: bool = pydantic.Field(description="True when the rule changes something in the plan weeks.")
    plan_weeks: list[int]
    note: str | None = None
    question: str | None = pydantic.Field(None, description="What the log cannot settle; ask the planner.")


class OneOff(pydantic.BaseModel):
    label: str
    rows: list[int]
    reason: str


class MiningResult(pydantic.BaseModel):
    rows: int
    changed_or_rejected: int
    explained: int
    discoveries: list[Discovery]
    one_offs: list[OneOff]


# Helpers ------------------------------------------------------------------------------------


def _years(rows: list[Row]) -> list[int]:
    return sorted({row.date.year for row in rows})


def _comments(rows: list[Row]) -> dict[str, int]:
    counts = collections.Counter(row.comment for row in rows if row.comment)
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _evidence(support: list[Row], against: list[Row], summary: str) -> Evidence:
    total = len(support) + len(against)
    first_seen = min((row.date for row in support), default=None)
    last_seen = max((row.date for row in support), default=None)
    newest_year = max((row.date.year for row in support + against), default=None)
    stopped = last_seen is not None and newest_year > last_seen.year
    if last_seen is not None:
        summary += f" Seen from {first_seen:%d %b %Y} to {last_seen:%d %b %Y}."
    if stopped:
        count = sum(1 for row in against if row.date.year == newest_year)
        summary += f" Not applied since: in {newest_year}, {count} row(s) go against it and none follow it."
    return Evidence(
        support=len(support),
        against=len(against),
        share=round(len(support) / total, 3) if total else 0.0,
        years=_years(support),
        support_rows=sorted(row.id for row in support),
        against_rows=sorted(row.id for row in against),
        comments=_comments(support),
        summary=summary,
        first_seen=first_seen.isoformat() if first_seen else None,
        last_seen=last_seen.isoformat() if last_seen else None,
        stopped=stopped,
    )


def stopped_reason(evidence: Evidence) -> str:
    """Why a stopped habit is not proposed as an active rule."""
    return f"last seen {evidence.last_seen}; not applied since"


def _passes(support: list[Row], against: list[Row], limits: Thresholds) -> bool:
    total = len(support) + len(against)
    return (
        len(support) >= limits.min_support
        and len(_years(support)) >= limits.min_years
        and total > 0
        and len(support) / total >= limits.min_share
    )


def _slug(*parts: object) -> str:
    return "-".join(re.sub(r"[^a-z0-9]+", "-", str(part).lower()).strip("-") for part in parts)


def _day_of_year(day: datetime.date) -> int:
    """Day of the year in a fixed non-leap year, so that years compare."""
    return datetime.date(2001, day.month, min(day.day, 28) if day.month == 2 else day.day).timetuple().tm_yday


def _quote_comments(comments: dict[str, int]) -> str:
    if not comments:
        return "No row has a comment."
    parts = [f"'{text}' ({count})" for text, count in comments.items()]
    return "Planner comments: " + ", ".join(parts) + "."


def _weeks_text(weeks: list[int]) -> str:
    if not weeks:
        return "no plan week"
    if len(weeks) == 1:
        return f"week {weeks[0]}"
    if weeks == list(range(weeks[0], weeks[-1] + 1)):
        return f"weeks {weeks[0]} to {weeks[-1]}"
    return "weeks " + ", ".join(str(week) for week in weeks)


class PlanCalendar:
    """Maps dates of past years onto the weeks of the plan."""

    def __init__(self, data: dict):
        self.start: datetime.date = data["planning_start"]
        self.weeks: list[int] = list(data["weeks"])

    def monday(self, week: int) -> datetime.date:
        return self.start + datetime.timedelta(days=7 * (week - 1))

    @property
    def end(self) -> datetime.date:
        return self.monday(self.weeks[-1]) + datetime.timedelta(days=6)

    def same_day(self, day: datetime.date, year: int) -> datetime.date:
        return datetime.date(year, day.month, min(day.day, 28) if day.month == 2 else day.day)

    @staticmethod
    def nearest_monday(day: datetime.date) -> datetime.date:
        offset = day.weekday()
        return day - datetime.timedelta(days=offset) if offset <= 3 else day + datetime.timedelta(days=7 - offset)

    def week_of(self, day: datetime.date) -> int | None:
        """The plan week whose Monday is nearest to the same calendar day in the plan's year(s)."""
        for year in sorted({self.start.year, self.end.year}):
            monday = self.nearest_monday(self.same_day(day, year))
            week = (monday - self.start).days // 7 + 1
            if week in self.weeks:
                return week
        return None

    def weeks_in_months(self, months: list[int]) -> list[int]:
        return [week for week in self.weeks if self.monday(week).month in months]

    def describe(self) -> str:
        return f"weeks {self.weeks[0]} to {self.weeks[-1]}, {self.start:%d %b} to {self.end:%d %b %Y}"


# Detectors ----------------------------------------------------------------------------------


def find_rounding(rows: list[Row], data: dict, cal: PlanCalendar, limits: Thresholds) -> list[Discovery]:
    """A supplier whose order lines always end on a multiple of N, most of them rounded by the planner."""
    found = []
    ordered = [row for row in rows if row.ordered]
    for supplier_id in sorted({row.supplier_id for row in ordered}):
        group = [row for row in ordered if row.supplier_id == supplier_id]
        for multiple in sorted(limits.multiples, reverse=True):
            rounded = [
                row
                for row in group
                if row.changed and row.suggested % multiple and not row.final % multiple
                and abs(row.final - row.suggested) < multiple
            ]
            on_multiple = [row for row in group if not row.final % multiple]
            against = [row for row in group if row.final % multiple]
            if len(rounded) < limits.min_support or len(_years(rounded)) < limits.min_years:
                continue
            if len(on_multiple) / len(group) < limits.min_share:
                continue
            name = data["suppliers"][supplier_id]["name"]
            others = [row for row in ordered if row.supplier_id != supplier_id]
            others_on = sum(1 for row in others if not row.final % multiple)
            up = sum(1 for row in rounded if row.final > row.suggested)
            summary = (
                f"{len(on_multiple)} of {len(group)} order lines of {name} end on a multiple of {multiple}. "
                f"The planner rounded {len(rounded)} of them ({up} up, {len(rounded) - up} down); "
                f"the others were suggested that way. "
                f"For comparison, {others_on} of {len(others)} lines of the other suppliers "
                f"({others_on / max(len(others), 1):.0%}) are multiples of {multiple}. "
                + _quote_comments(_comments(rounded))
            )
            evidence = _evidence(on_multiple, against, summary)
            evidence.comments = _comments(rounded)
            has_lane = any(lane_supplier == supplier_id for lane_supplier, _ in data["lanes"])
            found.append(
                Discovery(
                    id=_slug("rounding", name, multiple),
                    pattern="rounding",
                    title=f"{name}: order only in multiples of {multiple}",
                    rule=schema.Rule(
                        kind="line_multiple",
                        description=f"Order from {name} only in multiples of {multiple} units.",
                        suppliers=schema.SupplierSelector(names=[name]),
                        params=schema.Params(multiple=multiple),
                    ),
                    evidence=evidence,
                    affects_plan=has_lane,
                    plan_weeks=list(cal.weeks) if has_lane else [],
                    note=None if has_lane else f"{name} supplies no product in the current data.",
                )
            )
            break
    return found


def _period_title(days: list[datetime.date]) -> str:
    months = sorted({day.month for day in days})
    span = max(_day_of_year(day) for day in days) - min(_day_of_year(day) for day in days)
    if len(months) == 1:
        month = calendar.month_name[months[0]]
        if span > 14:
            return f"in {month}"
        middle = sorted(day.day for day in days)[len(days) // 2]
        part = "early" if middle <= 10 else "mid" if middle <= 20 else "late"
        return f"in {part}-{month}"
    return f"from {min(days, key=_day_of_year):%d %B} to {max(days, key=_day_of_year):%d %B}"


def find_pauses(rows: list[Row], data: dict, cal: PlanCalendar, limits: Thresholds) -> list[Discovery]:
    """A supplier whose suggestions are always rejected around the same calendar date, in several years."""
    found = []
    for supplier_id in sorted({row.supplier_id for row in rows}):
        supplier_rows = [row for row in rows if row.supplier_id == supplier_id]
        rejected = sorted((row for row in supplier_rows if row.rejected), key=lambda row: _day_of_year(row.date))
        clusters: list[list[Row]] = []
        for row in rejected:
            if clusters and _day_of_year(row.date) - _day_of_year(clusters[-1][-1].date) <= limits.pause_gap_days:
                clusters[-1].append(row)
            else:
                clusters.append([row])
        name = data["suppliers"][supplier_id]["name"]
        for cluster in clusters:
            # Orders placed in the same weeks of the year speak against the break. The dates of a
            # week move by a few days from year to year, so allow 3 days, but stay in the months of
            # the break: a break "in August" is not contradicted by an order on 1 September.
            low = min(_day_of_year(row.date) for row in cluster) - 3
            high = max(_day_of_year(row.date) for row in cluster) + 3
            months = sorted({row.date.month for row in cluster})
            against = [
                row
                for row in supplier_rows
                if row.ordered and low <= _day_of_year(row.date) <= high and row.date.month in months
            ]
            if not _passes(cluster, against, limits):
                continue
            mondays = sorted({row.date for row in cluster}, key=_day_of_year)
            whole_month = len(months) == 1 and _day_of_year(mondays[-1]) - _day_of_year(mondays[0]) >= 14
            if whole_month:
                weeks = cal.weeks_in_months(months)
            else:
                weeks = sorted({week for week in (cal.week_of(day) for day in mondays) if week is not None})

            # How far the break could reach: the nearest orders of this supplier before and after it.
            before, after = [], []
            for year in _years(cluster):
                first = min(row.date for row in cluster if row.date.year == year)
                last = max(row.date for row in cluster if row.date.year == year)
                prior = [row.date for row in supplier_rows if row.ordered and 0 < (first - row.date).days < 183]
                later = [row.date for row in supplier_rows if row.ordered and 0 < (row.date - last).days < 183]
                if prior:
                    before.append(max(prior))
                if later:
                    after.append(min(later))
            latest_before = max(before, key=_day_of_year) if before else None
            earliest_after = min(after, key=_day_of_year) if after else None

            seen = ", ".join(f"{day:%d %b %Y}" for day in sorted(mondays))
            summary = (
                f"All {len(cluster)} suggestions of {name} for the order weeks starting {seen} were rejected, "
                f"in {len(_years(cluster))} different years. {len(against)} orders of {name} were placed in these "
                f"weeks of the year. " + _quote_comments(_comments(cluster))
            )
            question = None
            if latest_before and earliest_after and not whole_month:
                window = (
                    f"Between {latest_before:%d %b} and {earliest_after:%d %b} the log has no order of {name}, "
                    f"so the break may be longer than the weeks seen."
                )
                possible = []
                start, end = cal.week_of(latest_before), cal.week_of(earliest_after)
                if start is not None and end is not None:
                    possible = [week for week in cal.weeks if start < week < end]
                if weeks and len(possible) > len(weeks):
                    question = (
                        f"{window} The log proves the break for {_weeks_text(weeks)} only. "
                        f"Should I block {_weeks_text(weeks)} only, or more of {_weeks_text(possible)}?"
                    )
                elif not weeks:
                    question = f"{window} How long is the break?"

            if weeks:
                week_spec = schema.WeekSpec(weeks=weeks)
                when = _weeks_text(weeks)
                note = None
            elif whole_month:
                year = cal.start.year
                month = months[0]
                week_spec = schema.WeekSpec(
                    from_date=datetime.date(year, month, 1).isoformat(),
                    to_date=datetime.date(year, month, calendar.monthrange(year, month)[1]).isoformat(),
                )
                when = f"{calendar.month_name[month]} {year}"
                note = f"This period is outside the plan ({cal.describe()}), so it changes nothing in the current plan."
            else:
                first_monday = cal.nearest_monday(cal.same_day(mondays[0], cal.start.year))
                last_monday = cal.nearest_monday(cal.same_day(mondays[-1], cal.start.year))
                week_spec = schema.WeekSpec(from_date=first_monday.isoformat(), to_date=last_monday.isoformat())
                when = f"the order weeks from {first_monday:%d %b %Y} to {last_monday:%d %b %Y}"
                note = f"This period is outside the plan ({cal.describe()}), so it changes nothing in the current plan."
            found.append(
                Discovery(
                    id=_slug("pause", name, f"{mondays[0]:%m-%d}"),
                    pattern="pause",
                    title=f"{name}: no orders {_period_title(mondays)}",
                    rule=schema.Rule(
                        kind="order_limit",
                        description=f"Place no orders with {name} in {when} (recurring break seen in the log).",
                        suppliers=schema.SupplierSelector(names=[name]),
                        weeks=week_spec,
                        params=schema.Params(max_units=0),
                    ),
                    evidence=_evidence(cluster, against, summary),
                    affects_plan=bool(weeks),
                    plan_weeks=weeks,
                    note=note,
                    question=question,
                )
            )
    return found


def _runs(months: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for month in sorted(months):
        if runs and month == runs[-1][-1] + 1:
            runs[-1].append(month)
        else:
            runs.append([month])
    return runs


def find_seasonal(
    rows: list[Row], data: dict, cal: PlanCalendar, limits: Thresholds, skip_suppliers: set[int]
) -> list[Discovery]:
    """A category whose orders are raised (or cut) by about the same share in the same months every year."""
    found = []
    category_of = {product_id: product["category"] for product_id, product in data["products"].items()}
    ordered = [row for row in rows if row.ordered and row.supplier_id not in skip_suppliers]
    skipped = sorted(data["suppliers"][supplier_id]["name"] for supplier_id in skip_suppliers)
    for category in sorted({category_of.get(row.product_id) for row in ordered} - {None}):
        group = [row for row in ordered if category_of.get(row.product_id) == category]
        for direction in ("up", "down"):

            def moved(row: Row, direction: str = direction) -> bool:
                if direction == "up":
                    return row.ratio >= 1 + limits.min_change
                return row.ratio <= 1 - limits.min_change

            months = []
            for month in range(1, 13):
                in_month = [row for row in group if row.date.month == month]
                if in_month and sum(moved(row) for row in in_month) / len(in_month) >= limits.min_share:
                    months.append(month)
            for run in _runs(months):
                inside = [row for row in group if row.date.month in run]
                support = [row for row in inside if moved(row)]
                against = [row for row in inside if not moved(row)]
                if not _passes(support, against, limits):
                    continue
                outside = [row for row in group if row.date.month not in run]
                outside_moved = sum(moved(row) for row in outside)
                percent = round((statistics.median(row.ratio for row in support) - 1) * 100)
                low = min(row.ratio for row in support) - 1
                high = max(row.ratio for row in support) - 1
                first, last = calendar.month_name[run[0]], calendar.month_name[run[-1]]
                months_text = first if len(run) == 1 else f"{first} to {last}"
                verb = "raised" if direction == "up" else "cut"
                summary = (
                    f"In {months_text}, planners {verb} {len(support)} of {len(inside)} {category} order lines, "
                    f"by {low:+.0%} to {high:+.0%} (median {percent:+d}%), in {len(_years(support))} years. "
                    f"In the other months they did so for {outside_moved} of {len(outside)} lines. "
                    + _quote_comments(_comments(support))
                    + (f" Lines of {', '.join(skipped)} are left out: their rounding explains their changes." if skipped else "")
                )
                weeks = cal.weeks_in_months(run)
                year = cal.start.year
                rule = schema.Rule(
                    kind="demand_change",
                    description=f"{category} demand is {percent:+d}% in {months_text} (seasonal habit seen in the log).",
                    products=schema.ProductSelector(categories=[category]),
                    weeks=schema.WeekSpec(
                        from_date=datetime.date(year, run[0], 1).isoformat(),
                        to_date=datetime.date(year, run[-1], calendar.monthrange(year, run[-1])[1]).isoformat(),
                    ),
                    params=schema.Params(percent_change=percent),
                )
                found.append(
                    Discovery(
                        id=_slug("seasonal", category, direction, f"{run[0]:02d}-{run[-1]:02d}"),
                        pattern="seasonal",
                        title=f"{category}: orders {verb} by about {abs(percent)}% in {months_text}",
                        rule=rule,
                        evidence=_evidence(support, against, summary),
                        affects_plan=bool(weeks),
                        plan_weeks=weeks,
                        note=None if weeks else (
                            f"{months_text} is outside the plan ({cal.describe()}), so it changes nothing in the current plan."
                        ),
                        question=(
                            f"The log shows that planners ordered about {abs(percent)}% {'more' if direction == 'up' else 'less'} "
                            f"{category} in {months_text}. Should I store this as a demand change, or was there another reason?"
                        ),
                    )
                )
    return found


def find_caps(rows: list[Row], data: dict, cal: PlanCalendar, limits: Thresholds) -> list[Discovery]:
    """Order lines of one scope that planners always cut back to the same largest quantity."""
    found = []
    ordered = [row for row in rows if row.ordered]
    scopes = {
        "warehouse": lambda row: (row.warehouse_id,),
        "supplier": lambda row: (row.supplier_id,),
        "product": lambda row: (row.product_id,),
        "product-warehouse": lambda row: (row.product_id, row.warehouse_id),
    }
    for scope, key in scopes.items():
        groups: dict[tuple, list[Row]] = collections.defaultdict(list)
        for row in ordered:
            groups[key(row)].append(row)
        for values, group in sorted(groups.items()):
            top = max(row.final for row in group)
            cut = [row for row in group if row.changed and row.final == top and row.suggested > top]
            above = [row for row in group if row.final > top]
            if not _passes(cut, above, limits):
                continue
            selection: dict = {}
            names = []
            if scope in ("product", "product-warehouse"):
                product = data["products"][values[0]]["name"]
                selection["products"] = schema.ProductSelector(names=[product])
                names.append(product)
            if scope == "supplier":
                supplier = data["suppliers"][values[0]]["name"]
                selection["suppliers"] = schema.SupplierSelector(names=[supplier])
                names.append(supplier)
            if scope in ("warehouse", "product-warehouse"):
                warehouse = data["warehouses"][values[-1]]["name"]
                selection["warehouses"] = [warehouse]
                names.append(warehouse)
            label = " in ".join(names)
            summary = (
                f"Planners cut {len(cut)} suggestions for {label} back to exactly {top} units; "
                f"no order line was ever larger. " + _quote_comments(_comments(cut))
            )
            found.append(
                Discovery(
                    id=_slug("cap", scope, *values, top),
                    pattern="cap",
                    title=f"{label}: at most {top} units per order line",
                    rule=schema.Rule(
                        kind="order_limit",
                        description=f"Order at most {top} units per order line for {label}.",
                        params=schema.Params(max_units=top),
                        **selection,
                    ),
                    evidence=_evidence(cut, above, summary),
                    affects_plan=True,
                    plan_weeks=list(cal.weeks),
                )
            )
    return found


# One-offs and the whole run -------------------------------------------------------------


def _one_off_reason(group: list[Row], limits: Thresholds) -> str:
    years = _years(group)
    suppliers = {row.supplier_id for row in group}
    products = {row.product_id for row in group}
    up = sum(1 for row in group if row.ordered and row.final > row.suggested)
    down = sum(1 for row in group if row.ordered and row.final < row.suggested)
    rejected = sum(1 for row in group if row.rejected)
    moves = ", ".join(
        text for count, text in ((up, f"{up} raised"), (down, f"{down} cut"), (rejected, f"{rejected} rejected")) if count
    )
    if len(group) < limits.min_support:
        return f"Only {len(group)} row(s) ({moves}): too few to be a rule."
    if len(years) < limits.min_years:
        return f"{len(group)} rows ({moves}), all in {years[0]}: a one-time decision, not a habit."
    return (
        f"{len(group)} rows ({moves}) spread over {len(suppliers)} supplier(s), {len(products)} product(s) "
        f"and {len(years)} years; no detector finds a common supplier, period or amount in them: no rule."
    )


def find_one_offs(rows: list[Row], explained: set[int], limits: Thresholds) -> list[OneOff]:
    rest = [row for row in rows if (row.changed or row.rejected) and row.id not in explained]
    groups: dict[str, list[Row]] = collections.defaultdict(list)
    for row in rest:
        groups[row.comment or "(no comment)"].append(row)
    return [
        OneOff(label=label, rows=[row.id for row in group], reason=_one_off_reason(group, limits))
        for label, group in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
    ]


def discover(rows: list[Row], data: dict, limits: Thresholds | None = None) -> MiningResult:
    """Find the patterns in the log. Returns proposals only; nothing is activated."""
    limits = limits or Thresholds()
    cal = PlanCalendar(data)
    rounding = find_rounding(rows, data, cal, limits)
    rounding_suppliers = {
        supplier_id
        for supplier_id, supplier in data["suppliers"].items()
        for found in rounding
        if supplier["name"] in found.rule.suppliers.names
    }
    discoveries = (
        rounding
        + find_pauses(rows, data, cal, limits)
        + find_seasonal(rows, data, cal, limits, rounding_suppliers)
        + find_caps(rows, data, cal, limits)
    )
    discoveries.sort(key=lambda found: (not found.affects_plan, -found.evidence.support, found.id))
    by_id = {row.id: row for row in rows}
    explained = {
        row_id
        for found in discoveries
        for row_id in found.evidence.support_rows
        if by_id[row_id].changed or by_id[row_id].rejected
    }
    changed_or_rejected = sum(1 for row in rows if row.changed or row.rejected)
    return MiningResult(
        rows=len(rows),
        changed_or_rejected=changed_or_rejected,
        explained=len(explained),
        discoveries=discoveries,
        one_offs=find_one_offs(rows, explained, limits),
    )


def discover_file(path: str | Path, data: dict, limits: Thresholds | None = None) -> MiningResult:
    return discover(mining_log.load(path), data, limits)

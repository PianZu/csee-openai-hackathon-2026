"""Resolve the human-readable parts of a rule to data IDs.

Resolution never guesses. A name that matches nothing or several entities, and a value that
a rule needs but the data lacks, become ``Issue`` objects that the validators turn into a
question or a data gap.
"""

import dataclasses
import datetime
import difflib
import re

from app import data_audit
from app.rules import schema


@dataclasses.dataclass(frozen=True)
class Issue:
    """A reason why a rule cannot be compiled as written."""

    # Blocking: unknown_name | ambiguous_name | missing_value | bad_value | ambiguous_scope | bad_week.
    # Not blocking: note (an assumption that the explanation states).
    code: str
    message: str
    names: tuple[str, ...] = ()


class ResolveError(Exception):
    """Raised when a rule refers to something that cannot be resolved."""

    def __init__(self, issues: list[Issue]):
        super().__init__("; ".join(issue.message for issue in issues))
        self.issues = issues


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _singular(word: str) -> str:
    for ending, replacement in (("ies", "y"), ("es", ""), ("s", "")):
        if word.endswith(ending) and len(word) > len(ending) + 2:
            return word[: -len(ending)] + replacement
    return word


def _tokens(text: str) -> set[str]:
    return {_singular(token) for token in _normalize(text).split()}


def match_name(query: str, candidates: dict[int, str], entity: str) -> int:
    """Return the ID whose name matches ``query``; raise ResolveError if none or several match."""
    normalized = _normalize(query)
    exact = [entity_id for entity_id, name in candidates.items() if _normalize(name) == normalized]
    if len(exact) == 1:
        return exact[0]
    query_tokens = _tokens(query)
    covering = [entity_id for entity_id, name in candidates.items() if query_tokens and query_tokens <= _tokens(name)]
    if len(covering) == 1:
        return covering[0]
    if len(covering) > 1:
        names = tuple(sorted(candidates[entity_id] for entity_id in covering))
        raise ResolveError(
            [Issue("ambiguous_name", f"'{query}' matches several {entity}s: {', '.join(names)}.", (query, *names))]
        )
    by_normalized = {_normalize(name): entity_id for entity_id, name in candidates.items()}
    close = difflib.get_close_matches(normalized, list(by_normalized), n=2, cutoff=0.85)
    if len(close) == 1:
        return by_normalized[close[0]]
    raise ResolveError([Issue("unknown_name", f"No {entity} is called '{query}'.", (query,))])


class Resolver:
    """Resolves rule parts against one version of the data (after data changes and facts)."""

    def __init__(
        self,
        data: dict,
        supplier_countries: dict[int, str] | None = None,
        audit_findings: list[data_audit.Finding] | None = None,
    ):
        self.data = data
        # Country corrections from approved data-fact rules, by supplier ID.
        self.supplier_countries = supplier_countries or {}
        self.audit_findings = audit_findings or []

    # Basic lookups -------------------------------------------------------------------

    def product_names(self) -> dict[int, str]:
        return {product_id: product["name"] for product_id, product in self.data["products"].items()}

    def supplier_names(self) -> dict[int, str]:
        return {supplier_id: supplier["name"] for supplier_id, supplier in self.data["suppliers"].items()}

    def warehouse_names(self) -> dict[int, str]:
        return {warehouse_id: warehouse["name"] for warehouse_id, warehouse in self.data["warehouses"].items()}

    def categories(self) -> list[str]:
        return sorted({product["category"] for product in self.data["products"].values()})

    def supplier_country(self, supplier_id: int) -> tuple[str | None, str | None]:
        """Return (official country name or None, raw value) for a supplier."""
        if supplier_id in self.supplier_countries:
            value = self.supplier_countries[supplier_id]
            return data_audit.canonical_country(value) or data_audit.code_hint(value) or None, value
        raw = self.data["suppliers"][supplier_id]["country"]
        if raw is None or not raw.strip():
            return None, raw
        return data_audit.canonical_country(raw) or data_audit.code_hint(raw) or None, raw

    def suppliers_of(self, product_id: int) -> list[int]:
        return sorted(supplier_id for supplier_id, lane_product in self.data["lanes"] if lane_product == product_id)

    def country(self, text: str) -> str:
        """Return the official name of a country that a rule names."""
        name = data_audit.canonical_country(text)
        if name is None:
            hint = data_audit.code_hint(text)
            if hint and len(text.strip()) <= 3:
                return hint
            raise ResolveError([Issue("unknown_name", f"'{text}' is not a country I know.", (text,))])
        return name

    def category(self, text: str) -> str:
        wanted = _tokens(text)
        found = [category for category in self.categories() if _tokens(category) == wanted]
        if len(found) == 1:
            return found[0]
        raise ResolveError(
            [Issue("unknown_name", f"No product category is called '{text}'. Categories: {', '.join(self.categories())}.", (text,))]
        )

    # Selectors -----------------------------------------------------------------------

    def products(self, selector: schema.ProductSelector) -> tuple[list[int], list[Issue]]:
        """Return the product IDs and the data issues that affect the selection."""
        names = self.product_names()
        issues: list[Issue] = []
        errors: list[Issue] = []
        chosen: set[int] = set(names) if selector.all else set()
        for name in selector.names:
            try:
                chosen.add(match_name(name, names, "product"))
            except ResolveError as error:
                errors += error.issues
        for text in selector.categories:
            try:
                category = self.category(text)
                chosen |= {pid for pid, product in self.data["products"].items() if product["category"] == category}
            except ResolveError as error:
                errors += error.issues
        for word in selector.name_contains:
            matched = self._name_contains(word)
            if not matched:
                errors.append(Issue("unknown_name", f"No product name contains '{word}'.", (word,)))
            chosen |= matched
        for supplier in selector.supplied_by:
            try:
                supplier_id = match_name(supplier, self.supplier_names(), "supplier")
                chosen |= {pid for sid, pid in self.data["lanes"] if sid == supplier_id}
            except ResolveError as error:
                errors += error.issues
        if selector.supplied_from_countries:
            matched, country_issues = self._from_countries(selector.supplied_from_countries, selector.country_match)
            chosen |= matched
            issues += country_issues
        if selector.exclude_supplied_from_countries:
            # Without supplied_from_countries, country_match tells which products the exclusion removes:
            # "all" removes only products whose suppliers are all there. Unset keeps "any".
            exclude_match = None if selector.supplied_from_countries else selector.country_match
            matched, country_issues = self._from_countries(
                selector.exclude_supplied_from_countries, exclude_match or "any"
            )
            chosen -= matched
            issues += [issue for issue in country_issues if issue not in issues]
        for name in selector.exclude_names:
            try:
                chosen.discard(match_name(name, names, "product"))
            except ResolveError as error:
                errors += error.issues
        for text in selector.exclude_categories:
            try:
                category = self.category(text)
                chosen -= {pid for pid, product in self.data["products"].items() if product["category"] == category}
            except ResolveError as error:
                errors += error.issues
        for word in selector.exclude_name_contains:
            chosen -= self._name_contains(word)
        if errors:
            raise ResolveError(errors)
        return sorted(chosen), issues

    def _name_contains(self, word: str) -> set[int]:
        wanted = _tokens(word)
        return {pid for pid, name in self.product_names().items() if wanted and wanted <= _tokens(name)}

    def _from_countries(self, countries: list[str], match: str | None) -> tuple[set[int], list[Issue]]:
        """Products with suppliers in ``countries``; reports suppliers whose country is unknown."""
        wanted = {self.country(text) for text in countries}
        issues: list[Issue] = []
        matched: set[int] = set()
        mixed: list[str] = []
        unknown_suppliers: dict[int, list[str]] = {}
        coded: set[int] = set()
        for product_id, product in sorted(self.data["products"].items()):
            suppliers = self.suppliers_of(product_id)
            inside = outside = 0
            for supplier_id in suppliers:
                country, raw = self.supplier_country(supplier_id)
                if country is not None and data_audit.canonical_country(raw) is None:
                    coded.add(supplier_id)
                if country is None:
                    unknown_suppliers.setdefault(supplier_id, []).append(product["name"])
                elif country in wanted:
                    inside += 1
                else:
                    outside += 1
            if inside and outside:
                mixed.append(product["name"])
            if (match == "all" and inside and not outside) or (match != "all" and inside):
                matched.add(product_id)
        for supplier_id, product_names in sorted(unknown_suppliers.items()):
            supplier = self.data["suppliers"][supplier_id]
            _, raw = self.supplier_country(supplier_id)
            if raw is None or not str(raw).strip():
                message = (
                    f"Supplier {supplier['name']} has no country in the data, so I cannot tell whether "
                    f"{', '.join(product_names)} count as products from {', '.join(sorted(wanted))}."
                )
                issues.append(Issue("missing_value", message, (supplier["name"], *product_names)))
            else:
                hint = data_audit.code_hint(str(raw))
                meaning = f" (probably {hint})" if hint else ""
                message = (
                    f"Supplier {supplier['name']} has the country value '{raw}'{meaning}, which is not a full "
                    f"country name. Please confirm the country of {supplier['name']}."
                )
                issues.append(Issue("bad_value", message, (supplier["name"], str(raw), *product_names)))
        for supplier_id in sorted(coded):
            supplier = self.data["suppliers"][supplier_id]
            _, raw = self.supplier_country(supplier_id)
            country, _ = self.supplier_country(supplier_id)
            issues.append(
                Issue(
                    "note",
                    f"The data stores the country of {supplier['name']} as the code '{raw}'; I read it as {country}.",
                    (supplier["name"], str(raw)),
                )
            )
        if mixed and match is None:
            issues.append(
                Issue(
                    "ambiguous_scope",
                    f"These products have suppliers in {', '.join(sorted(wanted))} and also in other countries: "
                    f"{', '.join(mixed)}.",
                    tuple(mixed),
                )
            )
        return matched, issues

    def suppliers(self, selector: schema.SupplierSelector) -> tuple[list[int] | None, list[Issue]]:
        """Return supplier IDs (None = all suppliers) and data issues."""
        if selector.is_empty():
            return None, []
        chosen: set[int] = set()
        errors: list[Issue] = []
        issues: list[Issue] = []
        for name in selector.names:
            try:
                chosen.add(match_name(name, self.supplier_names(), "supplier"))
            except ResolveError as error:
                errors += error.issues
        if selector.countries:
            wanted = {self.country(text) for text in selector.countries}
            for supplier_id, supplier in sorted(self.data["suppliers"].items()):
                country, raw = self.supplier_country(supplier_id)
                if country in wanted:
                    chosen.add(supplier_id)
                    if data_audit.canonical_country(raw) is None:
                        issues.append(
                            Issue(
                                "note",
                                f"The data stores the country of {supplier['name']} as the code '{raw}'; "
                                f"I read it as {country}.",
                                (supplier["name"], str(raw)),
                            )
                        )
                elif country is None:
                    code = "missing_value" if not raw else "bad_value"
                    detail = "has no country in the data" if not raw else f"has the country value '{raw}'"
                    issues.append(
                        Issue(
                            code,
                            f"Supplier {supplier['name']} {detail}, so I cannot tell whether it is a supplier "
                            f"in {', '.join(sorted(wanted))}.",
                            (supplier["name"],),
                        )
                    )
        if selector.exclude_names:
            if not selector.names and not selector.countries:
                chosen = set(self.data["suppliers"])
            for name in selector.exclude_names:
                try:
                    chosen.discard(match_name(name, self.supplier_names(), "supplier"))
                except ResolveError as error:
                    errors += error.issues
        if errors:
            raise ResolveError(errors)
        return sorted(chosen), issues

    def warehouses(self, names: list[str]) -> list[int] | None:
        """Return warehouse IDs (None = all warehouses)."""
        if not names:
            return None
        return sorted({match_name(name, self.warehouse_names(), "warehouse") for name in names})

    def week_of(self, iso_date: str) -> int:
        """Return the plan week that contains a date (may be outside the plan)."""
        day = datetime.date.fromisoformat(iso_date)
        return (day - self.data["planning_start"]).days // 7 + 1

    def month_of(self, week: int) -> str:
        """Return the month (YYYY-MM) of a plan week: a week belongs to the month of its Monday."""
        monday = self.data["planning_start"] + datetime.timedelta(days=7 * (week - 1))
        return f"{monday.year:04d}-{monday.month:02d}"

    def weeks(self, spec: schema.WeekSpec) -> list[int]:
        """Return the plan weeks of a week specification."""
        all_weeks = list(self.data["weeks"])
        first, last = all_weeks[0], all_weeks[-1]
        if spec.is_empty():
            selected = set(all_weeks)
        else:
            start = spec.from_week or (self.week_of(spec.from_date) if spec.from_date else first)
            end = spec.to_week or (self.week_of(spec.to_date) if spec.to_date else last)
            if spec.weeks:
                selected = set(spec.weeks)
                if spec.from_week or spec.to_week or spec.from_date or spec.to_date:
                    selected &= set(range(start, end + 1))
            elif spec.every_n_weeks:
                selected = set(range(start, end + 1, spec.every_n_weeks))
            else:
                selected = set(range(start, end + 1))
            if selected and (min(selected) > last or max(selected) < first):
                raise ResolveError(
                    [Issue("bad_week", f"Weeks {sorted(selected)} are outside the plan (weeks {first} to {last}).")]
                )
            selected &= set(all_weeks)
        if spec.mode == "except":
            selected = set(all_weeks) - selected
        return sorted(selected)

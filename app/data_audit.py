"""Read-only audit of the planning dataset.

Lists gaps and suspicious values without changing the database. Rules that depend on a
flagged value must report a data gap instead of guessing. Run:

    python -m app.data_audit --db data/db.sqlite
"""

import argparse
import contextlib
import dataclasses
import functools
import json
import sqlite3
import statistics
from pathlib import Path

COUNTRIES_FILE = Path(__file__).parent / "reference" / "countries.json"
# A lane price this many times above or below the median price of the same product is suspicious.
PRICE_OUTLIER_FACTOR = 10.0


@dataclasses.dataclass(frozen=True)
class Finding:
    """One data problem: which entity, which field, what is wrong."""

    entity: str
    entity_id: str
    name: str
    field: str
    value: object
    problem: str
    hint: str = ""


@functools.cache
def country_index() -> dict[str, str]:
    """Return a map from every known spelling or code (lower case) to the official name."""
    index = {}
    for country in json.loads(COUNTRIES_FILE.read_text(encoding="utf-8")):
        for alias in [country["name"], *country.get("names", [])]:
            index[alias.lower()] = country["name"]
    return index


def canonical_country(value: str | None) -> str | None:
    """Return the official country name for a full country name, or None if unknown.

    ISO codes are deliberately not accepted: a code such as "TH" is ambiguous data that
    the planner should confirm, so it is reported as a finding with the likely meaning.
    """
    if value is None:
        return None
    name = country_index().get(value.strip().lower())
    if name is None or len(value.strip()) <= 3:
        return None
    return name


def code_hint(value: str) -> str:
    """Return the country that an ISO code most likely means, or an empty string."""
    for country in json.loads(COUNTRIES_FILE.read_text(encoding="utf-8")):
        if value.strip().upper() in (country["alpha_2"], country["alpha_3"]):
            return country["name"]
    return ""


def audit(connection: sqlite3.Connection) -> list[Finding]:
    """Return every finding in the dataset, in a stable order."""
    connection.row_factory = sqlite3.Row
    findings: list[Finding] = []
    findings += _audit_suppliers(connection)
    findings += _audit_lanes(connection)
    findings += _audit_products(connection)
    findings += _audit_coverage(connection)
    findings += _audit_orders(connection)
    return findings


def audit_path(db_path: str) -> list[Finding]:
    """Audit the database file at ``db_path`` through a read-only connection."""
    with contextlib.closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)) as connection:
        return audit(connection)


def _audit_suppliers(connection: sqlite3.Connection) -> list[Finding]:
    findings = []
    for row in connection.execute("SELECT Id, Name, Country FROM Supplier ORDER BY Id"):
        country = row["Country"]
        if country is None or not country.strip():
            findings.append(Finding("supplier", str(row["Id"]), row["Name"], "Country", country, "missing"))
        elif canonical_country(country) is None:
            hint = code_hint(country)
            findings.append(
                Finding(
                    "supplier",
                    str(row["Id"]),
                    row["Name"],
                    "Country",
                    country,
                    "not a full country name",
                    f"probably {hint}" if hint else "",
                )
            )
    return findings


def _audit_lanes(connection: sqlite3.Connection) -> list[Finding]:
    findings = []
    rows = connection.execute(
        """SELECT sp.SupplierId, sp.ProductId, s.Name AS SupplierName, p.Name AS ProductName,
                  sp.Price, sp.LeadTimeWeeks, sp.MinOrderQuantity
           FROM Supplier_Product sp
           JOIN Supplier s ON s.Id = sp.SupplierId
           JOIN Product p ON p.Id = sp.ProductId
           ORDER BY sp.SupplierId, sp.ProductId"""
    ).fetchall()
    categories = dict(connection.execute("SELECT Id, Category FROM Product").fetchall())
    prices_by_category: dict[str, list[tuple[str, float]]] = {}
    for row in rows:
        lane_id = f"{row['SupplierId']}/{row['ProductId']}"
        prices_by_category.setdefault(categories[row["ProductId"]], []).append((lane_id, row["Price"]))
    planning_weeks = connection.execute("SELECT PlanningWeeks FROM Settings").fetchone()[0]
    for row in rows:
        lane_id = f"{row['SupplierId']}/{row['ProductId']}"
        lane_name = f"{row['SupplierName']} -> {row['ProductName']}"
        lead = row["LeadTimeWeeks"]
        if lead is None:
            findings.append(Finding("lane", lane_id, lane_name, "LeadTimeWeeks", lead, "missing"))
        elif lead <= 0 or lead >= planning_weeks:
            findings.append(Finding("lane", lane_id, lane_name, "LeadTimeWeeks", lead, "out of range"))
        others = [price for other_id, price in prices_by_category[categories[row["ProductId"]]] if other_id != lane_id]
        if len(others) >= 2:
            median = statistics.median(others)
            if row["Price"] > median * PRICE_OUTLIER_FACTOR or row["Price"] * PRICE_OUTLIER_FACTOR < median:
                same_product = [
                    other["Price"] for other in rows if other["ProductId"] == row["ProductId"] and other is not row
                ]
                findings.append(
                    Finding(
                        "lane",
                        lane_id,
                        lane_name,
                        "Price",
                        row["Price"],
                        "price outlier",
                        f"median price in category is {median:g}; other suppliers of this product: {same_product}",
                    )
                )
    return findings


def _audit_products(connection: sqlite3.Connection) -> list[Finding]:
    findings = []
    for row in connection.execute("SELECT Id, Name, ShelfLifeDays FROM Product ORDER BY Id"):
        if row["ShelfLifeDays"] <= 0:
            findings.append(
                Finding("product", str(row["Id"]), row["Name"], "ShelfLifeDays", row["ShelfLifeDays"], "not positive")
            )
    return findings


def _audit_coverage(connection: sqlite3.Connection) -> list[Finding]:
    """Report products without lanes and product/warehouse pairs without stock rows."""
    findings = []
    for row in connection.execute(
        "SELECT Id, Name FROM Product WHERE Id NOT IN (SELECT ProductId FROM Supplier_Product) ORDER BY Id"
    ):
        findings.append(Finding("product", str(row["Id"]), row["Name"], "Supplier_Product", None, "no supplier"))
    for row in connection.execute(
        """SELECT DISTINCT f.ProductId, r.WarehouseId, p.Name
           FROM Forecast f JOIN Retailer r ON r.Id = f.RetailerId JOIN Product p ON p.Id = f.ProductId
           WHERE NOT EXISTS (SELECT 1 FROM Stock s WHERE s.ProductId = f.ProductId AND s.WarehouseId = r.WarehouseId)
           ORDER BY f.ProductId, r.WarehouseId"""
    ):
        findings.append(
            Finding(
                "stock",
                f"{row['ProductId']}/{row['WarehouseId']}",
                row["Name"],
                "Quantity",
                None,
                "missing stock row (treated as 0)",
            )
        )
    return findings


def _audit_orders(connection: sqlite3.Connection) -> list[Finding]:
    findings = []
    start = connection.execute("SELECT PlanningStart FROM Settings").fetchone()[0]
    for row in connection.execute(
        "SELECT Id, OrderNumber, DeliveryDate FROM Purchase_Order WHERE Status = 'open' AND DeliveryDate < ? ORDER BY Id",
        (start,),
    ):
        findings.append(
            Finding(
                "purchase_order",
                str(row["Id"]),
                row["OrderNumber"],
                "DeliveryDate",
                row["DeliveryDate"],
                "open order due before planning start",
            )
        )
    return findings


def main() -> None:
    parser = argparse.ArgumentParser(description="List gaps and suspicious values in the dataset.")
    parser.add_argument("--db", default="data/db.sqlite")
    arguments = parser.parse_args()
    with sqlite3.connect(f"file:{arguments.db}?mode=ro", uri=True) as connection:
        for finding in audit(connection):
            print(json.dumps(dataclasses.asdict(finding), ensure_ascii=False))


if __name__ == "__main__":
    main()

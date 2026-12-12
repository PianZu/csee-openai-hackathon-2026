"""Write a changed copy of the dataset, to find hidden dependence on the example data.

    python -m scripts.make_variant_db --out /tmp/agnes_variant

Changes: new product, supplier and warehouse names; reordered IDs; three supplier countries; prices +7 %;
forecast +5 %; the plan starts 13 weeks later (all dates move with it). The data gaps stay. Writes
<out>/db.sqlite and <out>/rename.json (old text -> new text, for the hold-out builder).
"""

import argparse
import json
import pathlib
import shutil
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHIFT_DAYS = 91

PRODUCTS = {
    "Coconut Chips 100 g": "Coconut Crisps 90 g",
    "Mango Chips 80 g": "Papaya Chips 80 g",
    "Rice Crackers 150 g": "Rice Puffs 120 g",
    "Cashew Mix 200 g": "Almond Mix 200 g",
    "Banana Chips 120 g": "Plantain Chips 110 g",
    "Seaweed Snack 40 g": "Nori Bites 35 g",
    "Coconut Water 500 ml": "Coconut Juice 330 ml",
    "Ginger Shot 60 ml": "Turmeric Shot 60 ml",
    "Iced Green Tea 500 ml": "Iced Black Tea 500 ml",
    "Oat Drink 1 l": "Soy Drink 1 l",
    "Lime Soda 330 ml": "Lemon Soda 330 ml",
    "Cold Brew Coffee 250 ml": "Iced Latte 250 ml",
    "Jasmine Rice 1 kg": "Basmati Rice 1 kg",
    "Coconut Milk 400 ml": "Coconut Cream 400 ml",
    "Red Curry Paste 200 g": "Green Curry Paste 200 g",
    "Peanut Butter 350 g": "Almond Butter 300 g",
    "Olive Oil 500 ml": "Sunflower Oil 1 l",
    "Tomato Passata 700 g": "Chopped Tomatoes 400 g",
    "Shampoo 300 ml": "Hair Wash 250 ml",
    "Conditioner 300 ml": "Hair Balm 250 ml",
    "Body Lotion 250 ml": "Hand Cream 100 ml",
    "Hand Soap 300 ml": "Liquid Soap 500 ml",
    "Toothpaste 75 ml": "Mouthwash 500 ml",
    "Deodorant 50 ml": "Body Spray 150 ml",
    "Dish Soap 500 ml": "Dishwasher Tabs 40-pack",
    "Laundry Detergent 1 l": "Laundry Powder 2 kg",
    "Surface Cleaner 750 ml": "Glass Cleaner 500 ml",
    "Cleaning Sponges 5-pack": "Scrub Pads 3-pack",
    "Kitchen Roll 4-pack": "Paper Towels 6-pack",
    "Waste Bags 30-pack": "Bin Liners 20-pack",
}
SUPPLIERS = {
    "Lotavana Foods": "Chaophra Trading",
    "Brenkhof Produktion": "Almtaler Werke",
    "Mekoralis Trading": "Saigora Imports",
    "Siamelle Naturals": "Krungsa Organics",
    "Wiszelka Partners": "Vltava Supply",
    "Castorella Alimentos": "Douromar Foods",
}
COUNTRIES = {"Germany": "Austria", "Poland": "Czechia", "Spain": "Portugal"}
WAREHOUSES = {"Hamburg": "Bremen", "Munich": "Leipzig"}
MONTHS = {"January": "April", "February": "May", "March": "June"}


def _shift(column: str) -> str:
    return f"{column} = date({column}, '+{SHIFT_DAYS} days')"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data" / "db.sqlite"))
    parser.add_argument("--out", default="/tmp/agnes_variant")
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "db.sqlite"
    shutil.copy(args.db, target)

    with sqlite3.connect(target) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        for old, new in PRODUCTS.items():
            connection.execute("UPDATE Product SET Name = ? WHERE Name = ?", (new, old))
        for old, new in SUPPLIERS.items():
            connection.execute("UPDATE Supplier SET Name = ? WHERE Name = ?", (new, old))
        for old, new in COUNTRIES.items():
            connection.execute("UPDATE Supplier SET Country = ? WHERE Country = ?", (new, old))
        for old, new in WAREHOUSES.items():
            connection.execute("UPDATE Warehouse SET Name = ? WHERE Name = ?", (new, old))
        # Reverse the ID order, so that no ID or ID order from the original data stays valid.
        for table, column in [("Product", "Id"), ("Supplier_Product", "ProductId"), ("Stock", "ProductId"),
                              ("Forecast", "ProductId"), ("Purchase_Order", "ProductId")]:
            connection.execute(f"UPDATE {table} SET {column} = 200 - {column}")
        for table, column in [("Supplier", "Id"), ("Supplier_Product", "SupplierId"), ("Purchase_Order", "SupplierId")]:
            connection.execute(f"UPDATE {table} SET {column} = 50 - {column}")
        for table, column in [("Warehouse", "Id"), ("Stock", "WarehouseId"), ("Retailer", "WarehouseId"),
                              ("Purchase_Order", "WarehouseId")]:
            connection.execute(f"UPDATE {table} SET {column} = 10 - {column}")
        connection.execute("UPDATE Supplier_Product SET Price = round(Price * 1.07, 2)")
        connection.execute("UPDATE Forecast SET Quantity = CAST(round(Quantity * 1.05) AS INTEGER)")
        connection.execute(f"UPDATE Settings SET {_shift('PlanningStart')}")
        connection.execute(f"UPDATE Purchase_Order SET {_shift('OrderDate')}, {_shift('DeliveryDate')}")
        problems = connection.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise SystemExit(f"Foreign key problems: {problems[:5]}")

    rename = PRODUCTS | SUPPLIERS | COUNTRIES | WAREHOUSES | MONTHS
    # Short forms that texts use.
    rename |= {"Castorella": "Douromar", "Lotavana": "Chaophra", "Wiszelka": "Vltava", "Brenkhof": "Almtaler",
               "Mekoralis": "Saigora", "Siamelle": "Krungsa", "German": "Austrian", "Polish": "Czech",
               "Oat Drink": "Soy Drink", "Body Lotion": "Hand Cream", "Laundry Detergent": "Laundry Powder",
               "Deodorant": "Body Spray", "Peanut Butter": "Almond Butter", "Valencia": "Porto"}
    (out / "rename.json").write_text(json.dumps(rename, indent=1))
    print(f"Wrote {target} and {out / 'rename.json'}")


if __name__ == "__main__":
    main()

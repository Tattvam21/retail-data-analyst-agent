"""Make the invented retail data and save it as CSV files in data/raw."""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

RAW_FOLDER = Path(__file__).parent / "raw"
FIRST_DAY = date(2025, 10, 1)
LAST_DAY = date(2026, 12, 31)
NUMBER_OF_CUSTOMERS = 800
NUMBER_OF_ORDERS = 12_000

# The hidden pattern: earbuds come back more often than everything else.
EARBUDS_RETURN_RATE = 0.14
NORMAL_RETURN_RATE = 0.04

STORES = [
    (1, "Pune", "West"), (2, "Mumbai", "West"),
    (3, "Delhi", "North"), (4, "Jaipur", "North"),
    (5, "Chennai", "South"), (6, "Kolkata", "East"),
]
PRODUCTS = [
    (1, "Wireless Earbuds", "Audio", 2999), (2, "Headphones", "Audio", 4999),
    (3, "Bluetooth Speaker", "Audio", 3499), (4, "Smartphone", "Phones", 24999),
    (5, "Phone Case", "Accessories", 599), (6, "Fast Charger", "Accessories", 1299),
    (7, "Power Bank", "Accessories", 1999), (8, "Smart Watch", "Wearables", 7999),
    (9, "Fitness Band", "Wearables", 2499), (10, "Tablet", "Computers", 18999),
]
FIRST_NAMES = ["Asha", "Ravi", "Meera", "Arjun", "Neha", "Kabir", "Divya", "Rohan"]
LAST_NAMES = ["Sharma", "Patel", "Iyer", "Khan", "Das", "Singh", "Joshi", "Nair"]
SEGMENTS = ["Consumer", "Student", "Business"]


def make_customers(rng):
    customers = []
    for customer_id in range(1, NUMBER_OF_CUSTOMERS + 1):
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        email = f"customer{customer_id}@example.com"
        segment = rng.choices(SEGMENTS, weights=[60, 25, 15])[0]
        customers.append((customer_id, name, email, segment))
    return customers


def make_sales(rng):
    number_of_days = (LAST_DAY - FIRST_DAY).days + 1
    days = [FIRST_DAY + timedelta(days=n) for n in range(number_of_days)]
    # October to December is the festive season, so those days are busier.
    day_weights = [1.5 if day.month >= 10 else 1.0 for day in days]
    order_dates = sorted(rng.choices(days, weights=day_weights, k=NUMBER_OF_ORDERS))

    sales = []
    for order_id, order_date in enumerate(order_dates, start=1):
        store = rng.choice(STORES)
        product_id, product_name, _, list_price = rng.choice(PRODUCTS)
        customer_id = rng.randint(1, NUMBER_OF_CUSTOMERS)
        quantity = rng.choices([1, 2, 3], weights=[80, 15, 5])[0]
        discount = rng.choices([0, 10, 20], weights=[70, 20, 10])[0]
        unit_price = round(list_price * (100 - discount) / 100, 2)
        is_earbuds = product_name == "Wireless Earbuds"
        return_rate = EARBUDS_RETURN_RATE if is_earbuds else NORMAL_RETURN_RATE
        returned = rng.random() < return_rate
        sales.append((order_id, order_date, store[0], product_id,
                      customer_id, quantity, unit_price, returned))
    return sales


def save_csv(name, columns, rows):
    with open(RAW_FOLDER / f"{name}.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows(rows)
    print(f"{name}.csv: {len(rows)} rows")


def main():
    rng = random.Random(42)  # The fixed seed: same data every time.
    RAW_FOLDER.mkdir(exist_ok=True)
    save_csv("stores", ["store_id", "city", "region"], STORES)
    save_csv("products", ["product_id", "product_name", "category", "list_price"], PRODUCTS)
    save_csv("customers", ["customer_id", "full_name", "email", "segment"], make_customers(rng))
    save_csv("sales", ["order_id", "order_date", "store_id", "product_id", "customer_id",
                       "quantity", "unit_price", "returned"], make_sales(rng))


if __name__ == "__main__":
    main()

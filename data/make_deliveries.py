"""Make practice deliveries in data/incoming: one day file with mistakes, a file sent twice, and two small files."""

import csv
import random
import shutil
from datetime import date
from pathlib import Path

from generate_data import NUMBER_OF_CUSTOMERS, NUMBER_OF_ORDERS, PRODUCTS, RAW_FOLDER, STORES

INCOMING = Path(__file__).parent / "incoming"
DAY = date(2027, 1, 1)
COLUMNS = ["order_id", "order_date", "store_id", "product_id", "customer_id",
           "quantity", "unit_price", "returned"]


def make_orders(rng, first_id, how_many):
    orders = []
    for order_id in range(first_id, first_id + how_many):
        product = rng.choice(PRODUCTS)
        orders.append([order_id, DAY, rng.choice(STORES)[0], product[0],
                       rng.randint(1, NUMBER_OF_CUSTOMERS), 1, product[3], False])
    return orders


def make_mistakes(first_id):
    return [
        [first_id, DAY, 99, 1, 5, 1, 2999, False],                # no such store
        [first_id + 1, DAY, 1, 77, 5, 1, 2999, False],            # no such product
        [first_id + 2, DAY, 1, 1, "", 1, 2999, False],            # no customer
        [first_id + 3, DAY, 1, 1, 5, -2, 2999, False],            # a negative quantity
        [first_id + 4, "2031-05-01", 1, 1, 5, 1, 2999, False],    # a day in the future
        [1, DAY, 1, 1, 5, 1, 2999, False],                        # the number of an old, different order
        [first_id + 5, DAY, 1, 1],                                # a line that was cut off
    ]


def find_order_to_return():
    """An old order that the customer now brings back: the same row, with returned = True."""
    with open(RAW_FOLDER / "sales.csv", newline="", encoding="utf-8") as file:
        orders = [row for row in csv.reader(file)][1:]
    order = next(row for row in reversed(orders) if row[-1] == "False")
    return [*order[:-1], "True"]


def save(name, rows):
    # Write under another name first, so a waiting pipeline never reads half a file.
    part = INCOMING / f"{name}.part"
    with open(part, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    part.rename(INCOMING / f"{name}.csv")
    print(f"{name}.csv: {len(rows)} rows")


def main():
    rng = random.Random(7)
    INCOMING.mkdir(exist_ok=True)
    first_id = NUMBER_OF_ORDERS + 1
    day = make_orders(rng, first_id, 40)
    mistakes = make_mistakes(first_id + 100)
    save("sales_2027-01-01", [*day, *mistakes, find_order_to_return()])
    shutil.copy(INCOMING / "sales_2027-01-01.csv", INCOMING / "sales_2027-01-01_sent_again.csv")
    print("sales_2027-01-01_sent_again.csv: the same file, sent twice")
    save("small_1", make_orders(rng, first_id + 40, 5))
    save("small_2", [*day[-2:], *make_orders(rng, first_id + 45, 5)])  # Two orders we already have.


if __name__ == "__main__":
    main()

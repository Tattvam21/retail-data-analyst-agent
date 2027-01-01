"""Build the DuckDB database from the CSV files in data/raw."""

from pathlib import Path

import duckdb

DATA_FOLDER = Path(__file__).parents[2] / "data"
DB_FILE = DATA_FOLDER / "retail.duckdb"

CREATE_TABLES = """
CREATE TABLE stores (
    store_id INTEGER PRIMARY KEY,
    city     TEXT NOT NULL,
    region   TEXT NOT NULL
);
CREATE TABLE products (
    product_id   INTEGER PRIMARY KEY,
    product_name TEXT NOT NULL,
    category     TEXT NOT NULL,
    list_price   DECIMAL(10, 2) NOT NULL
);
CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY,
    full_name   TEXT NOT NULL,
    email       TEXT NOT NULL,
    segment     TEXT NOT NULL
);
CREATE TABLE sales (
    order_id    INTEGER PRIMARY KEY,
    order_date  DATE NOT NULL,
    store_id    INTEGER NOT NULL REFERENCES stores (store_id),
    product_id  INTEGER NOT NULL REFERENCES products (product_id),
    customer_id INTEGER NOT NULL REFERENCES customers (customer_id),
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    unit_price  DECIMAL(10, 2) NOT NULL CHECK (unit_price > 0),
    returned    BOOLEAN NOT NULL
);
"""

# The agent uses this view, so it never needs names or emails.
CREATE_SAFE_VIEW = """
CREATE VIEW customer_segments AS
SELECT customer_id, segment FROM customers
"""

# Sales must be last, because it points to the other three tables.
TABLES = ["stores", "products", "customers", "sales"]


def main():
    DB_FILE.unlink(missing_ok=True)
    with duckdb.connect(str(DB_FILE)) as con:
        con.execute(CREATE_TABLES)
        for table in TABLES:
            csv_file = DATA_FOLDER / "raw" / f"{table}.csv"
            con.execute(f"INSERT INTO {table} SELECT * FROM read_csv(?, header = true)",
                        [str(csv_file)])
            rows = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            print(f"{table}: {rows} rows")
        con.execute(CREATE_SAFE_VIEW)
    print("Database ready: data/retail.duckdb")


if __name__ == "__main__":
    main()

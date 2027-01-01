"""Build the DuckDB database from the CSV files in data/raw."""

from pathlib import Path

from src.pipeline.load_sales import LoadError, load_file, new_version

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


def build(db_file: Path = DB_FILE, raw_folder: Path = DATA_FOLDER / "raw") -> None:
    with new_version(db_file, start_empty=True) as con:
        con.execute(CREATE_TABLES)
        for table in ["stores", "products", "customers"]:
            con.execute(f"INSERT INTO {table} SELECT * FROM read_csv(?, header = true)",
                        [str(raw_folder / f"{table}.csv")])
            rows = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            print(f"{table}: {rows} rows")
        # Sales come last, because each sale points to the other three tables.
        report = load_file(con, raw_folder / "sales.csv")
        print(report)
        if report.problem:
            raise LoadError(f"The old database stays: {report}")
        con.execute(CREATE_SAFE_VIEW)


def main():
    build()
    print("Database ready: data/retail.duckdb")


if __name__ == "__main__":
    main()

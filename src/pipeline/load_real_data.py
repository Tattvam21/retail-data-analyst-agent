"""Load the real UK online shop data into its own database, data/real_retail.duckdb.

    uv run python -m src.pipeline.load_real_data

Data: Chen, D. (2012). Online Retail II. UCI Machine Learning Repository.
https://doi.org/10.24432/C5CG6D, licence CC BY 4.0. Our changes are the rules in this file.

It uses the same steps as load_sales.py: check, quarantine, skip repeats, then switch. The rules are different,
because one order has many rows here, guests have no customer number, and there are no stores.
"""

import csv
import io
import sys
import tempfile
import zipfile
from pathlib import Path

import duckdb
from python_calamine import CalamineWorkbook

from src.pipeline.load_sales import LoadError, new_version

DATA = Path(__file__).parents[2] / "data"
SOURCE = DATA / "real" / "online_retail_ii.zip"
REAL_DB = DATA / "real_retail.duckdb"
QUARANTINE_FILE = DATA / "quarantine" / "online_retail_ii.csv"
DOWNLOAD = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
COLUMNS = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]
MAX_BAD_SHARE = 0.05  # About 1 in 200 rows is bad. Many more would mean that something else is wrong.

CREATE_TABLE = """
CREATE TABLE real_sales (
    invoice     TEXT NOT NULL,
    stock_code  TEXT NOT NULL,
    description TEXT,
    quantity    INTEGER NOT NULL,         -- below zero when the order was cancelled
    sold_at     TIMESTAMP NOT NULL,
    unit_price  DECIMAL(10, 3) NOT NULL CHECK (unit_price > 0),  -- pounds
    customer_id INTEGER,                  -- empty when the shop did not save who bought it
    country     TEXT NOT NULL,
    returned    BOOLEAN NOT NULL,         -- a cancellation is its own row here
    is_product  BOOLEAN NOT NULL,         -- false for postage, fees, discounts and gift vouchers
    CHECK (returned = (quantity < 0) AND quantity <> 0)
)
"""

# Excel stores 85048 as 85048.0. Codes also differ only in capital letters, such as 85123a and 85123A.
CLEAN = r"""
CREATE TEMP TABLE clean AS
SELECT line, sheet,
    upper(regexp_replace(trim("Invoice"), '\.0$', '')) AS invoice,
    upper(regexp_replace(trim("StockCode"), '\.0$', '')) AS stock_code,
    nullif(trim("Description"), '') AS description,
    CASE WHEN regexp_full_match("Quantity", '-?\d+(\.0)?') THEN try_cast("Quantity" AS INTEGER) END AS quantity,
    try_cast("InvoiceDate" AS TIMESTAMP) AS sold_at,
    try_cast("Price" AS DECIMAL(10, 3)) AS unit_price,
    nullif(regexp_replace(trim("Customer ID"), '\.0$', ''), '') AS customer_text,
    try_cast(customer_text AS INTEGER) AS customer_id,
    nullif(trim("Country"), '') AS country,
    starts_with(invoice, 'C') AS returned,
    -- Real products have a code that starts with 5 digits. These few are products too.
    regexp_matches(stock_code, '^(\d{5}|DCGS|PADS$|SP1002$)') AS is_product
FROM raw
"""

# A row is a repeat when every value is the same. "first_sheet" shows if the first copy is in the other sheet.
CHECK_ROWS = r"""
CREATE TEMP TABLE checked AS
SELECT *,
    row_number() OVER same_row > 1 AS is_repeat,
    first_value(sheet) OVER same_row AS first_sheet,
    CASE
        WHEN coalesce(invoice, '') = '' OR coalesce(stock_code, '') = '' THEN 'missing order or product code'
        WHEN NOT regexp_full_match(invoice, '[CA]?\d{6}') THEN 'order number has an unknown form'
        WHEN starts_with(invoice, 'A') THEN 'accounting correction, not a sale'
        WHEN starts_with(stock_code, 'TEST') THEN 'test product'
        WHEN sold_at IS NULL OR sold_at NOT BETWEEN '2009-12-01' AND '2011-12-31' THEN 'date is missing or out of range'
        WHEN quantity IS NULL OR quantity = 0 THEN 'quantity is not a whole number'
        WHEN customer_text IS NOT NULL AND customer_id IS NULL THEN 'customer number cannot be read'
        WHEN country IS NULL THEN 'missing country'
        WHEN NOT returned AND quantity < 0 THEN 'stock correction, nobody bought it'
        WHEN returned AND quantity > 0 THEN 'cancelled order with a plus quantity'
        WHEN unit_price IS NULL OR unit_price <= 0 THEN 'price is not above zero'
    END AS reason
FROM clean
WINDOW same_row AS (PARTITION BY invoice, stock_code, description, quantity, sold_at, unit_price, customer_text, country
                    ORDER BY line)
"""


def read_workbook(con: duckdb.DuckDBPyConnection, source: Path) -> None:
    """Copy every row of every sheet into the table "raw", as text."""
    with zipfile.ZipFile(source) as archive:
        excel_files = [name for name in archive.namelist() if name.endswith(".xlsx")]
        if len(excel_files) != 1:
            raise LoadError("The zip file should hold exactly one Excel file.")
        workbook = CalamineWorkbook.from_filelike(io.BytesIO(archive.read(excel_files[0])))
    with tempfile.NamedTemporaryFile("w", suffix=".csv", newline="", encoding="utf-8") as text:
        writer = csv.writer(text)
        writer.writerow(["line", "sheet", *COLUMNS])
        line = 0
        for sheet in workbook.sheet_names:
            rows = workbook.get_sheet_by_name(sheet, load_merged_cells=False).to_python()
            if not rows or rows[0] != COLUMNS:
                raise LoadError(f"The sheet '{sheet}' does not have the expected columns.")
            for row in rows[1:]:
                line += 1
                writer.writerow([line, sheet, *row])
        text.flush()
        types = {name: "VARCHAR" for name in ["line", "sheet", *COLUMNS]} | {"line": "INTEGER"}
        con.execute(f"CREATE TEMP TABLE raw AS SELECT * FROM read_csv(?, header = true, delim = ',', quote = '\"', "
                    f"escape = '\"', auto_detect = false, columns = {types})", [text.name])
    if con.execute("SELECT count(*) FROM raw").fetchone()[0] != line:
        raise LoadError("Some rows were lost while reading the Excel file.")


def load(source: Path = SOURCE, db_file: Path = REAL_DB, quarantine: Path = QUARANTINE_FILE) -> dict:
    """Build the database from the start each time, so running it twice gives the same result."""
    with new_version(db_file, start_empty=True) as con:
        read_workbook(con, source)
        con.execute(CLEAN)
        con.execute(CHECK_ROWS)
        names = ["rows", "in both sheets", "repeated in one sheet", "quarantine", "loaded"]
        counts = dict(zip(names, con.execute("""
            SELECT count(*), count(*) FILTER (is_repeat AND sheet <> first_sheet),
                   count(*) FILTER (is_repeat AND sheet = first_sheet),
                   count(*) FILTER (NOT is_repeat AND reason IS NOT NULL),
                   count(*) FILTER (NOT is_repeat AND reason IS NULL) FROM checked""").fetchone()))
        if counts["quarantine"] > MAX_BAD_SHARE * counts["rows"]:
            raise LoadError(f"{counts['quarantine']} of {counts['rows']} rows are bad, so nothing was loaded.")

        con.execute(CREATE_TABLE)
        con.execute("""INSERT INTO real_sales
            SELECT invoice, stock_code, description, quantity, sold_at, unit_price, customer_id, country, returned, is_product
            FROM checked WHERE NOT is_repeat AND reason IS NULL ORDER BY line""")
        loaded = con.execute("SELECT count(*) FROM real_sales").fetchone()[0]
        if loaded != counts["loaded"] or counts["rows"] != sum(counts[name] for name in names[1:]):
            raise LoadError("The number of rows does not add up, so the old database stays.")

        quarantine.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"""COPY (SELECT reason, raw.* FROM checked JOIN raw USING (line)
                              WHERE NOT is_repeat AND reason IS NOT NULL ORDER BY line)
                        TO '{str(quarantine).replace("'", "''")}' (HEADER)""")
        counts["reasons"] = con.execute("""SELECT reason, count(*) FROM checked
            WHERE NOT is_repeat AND reason IS NOT NULL GROUP BY reason ORDER BY count(*) DESC, reason""").fetchall()
    return counts


def main():
    if not SOURCE.exists():
        sys.exit(f"Download the data first (45 MB):\n  mkdir -p data/real\n  curl -L -o {SOURCE.relative_to(DATA.parent)} {DOWNLOAD}")
    counts = load()
    for reason, number in counts.pop("reasons"):
        print(f"  quarantine, {reason}: {number:,}")
    for name, number in counts.items():
        print(f"{name}: {number:,}")
    print("Database ready: data/real_retail.duckdb")


if __name__ == "__main__":
    main()

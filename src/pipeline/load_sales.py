"""The receiving desk for new sales files: check every row, keep the bad ones aside, load the good ones.

    uv run python -m src.pipeline.load_sales              load the new files in data/incoming once
    uv run python -m src.pipeline.load_sales --every 60   look for new files every 60 seconds
"""

import argparse
import csv
import fcntl
import hashlib
import os
import shutil
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb

from src.database.safe_sql import DB_FILE

INCOMING = DB_FILE.parent / "incoming"
QUARANTINE = DB_FILE.parent / "quarantine"
FIRST_DAY = date(2025, 10, 1)  # The company has no orders before this day.
COLUMNS = ["order_id", "order_date", "store_id", "product_id", "customer_id",
           "quantity", "unit_price", "returned"]

# When this many rows are bad, the whole file is probably wrong, so nothing from it is loaded.
MAX_BAD_SHARE = 0.20
MIN_ROWS_TO_JUDGE = 100

# The memory of the pipeline: which files were already loaded.
CREATE_LOADED_FILES = """
CREATE TABLE IF NOT EXISTS loaded_files (
    file_hash   TEXT PRIMARY KEY,
    file_name   TEXT NOT NULL,
    loaded_at   TIMESTAMP NOT NULL DEFAULT current_timestamp,
    rows        INTEGER NOT NULL,
    added       INTEGER NOT NULL,
    now_returned INTEGER NOT NULL,
    repeated    INTEGER NOT NULL,
    quarantined INTEGER NOT NULL
)
"""

# Every value arrives as text, so one strange value cannot stop the load. The first problem found is the reason.
# DuckDB turns the text '1.5' into the whole number 2, so the patterns are checked first.
CHECK_ROWS = r"""
CREATE OR REPLACE TEMP TABLE checked AS
WITH typed AS (
    SELECT *,
        CASE WHEN regexp_full_match(order_id, '\d+') THEN try_cast(order_id AS INTEGER) END AS order_id_ok,
        CASE WHEN regexp_full_match(order_date, '\d{4}-\d{2}-\d{2}') THEN try_cast(order_date AS DATE) END AS order_date_ok,
        CASE WHEN regexp_full_match(store_id, '\d+') THEN try_cast(store_id AS INTEGER) END AS store_id_ok,
        CASE WHEN regexp_full_match(product_id, '\d+') THEN try_cast(product_id AS INTEGER) END AS product_id_ok,
        CASE WHEN regexp_full_match(customer_id, '\d+') THEN try_cast(customer_id AS INTEGER) END AS customer_id_ok,
        CASE WHEN regexp_full_match(quantity, '-?\d+') THEN try_cast(quantity AS INTEGER) END AS quantity_ok,
        CASE WHEN regexp_full_match(unit_price, '-?\d+(\.\d{1,2})?') THEN try_cast(unit_price AS DECIMAL(10, 2)) END AS unit_price_ok,
        CASE lower(returned) WHEN 'true' THEN true WHEN 'false' THEN false END AS returned_ok
    FROM raw
)
SELECT *, CASE
    WHEN coalesce(order_id, '') = '' OR coalesce(store_id, '') = ''
      OR coalesce(product_id, '') = '' OR coalesce(customer_id, '') = '' THEN 'missing id'
    WHEN order_id_ok IS NULL THEN 'order_id is not a number'
    WHEN order_date_ok IS NULL THEN 'order_date cannot be read'
    WHEN order_date_ok < $first_day THEN 'order_date is too early'
    WHEN order_date_ok > $last_day THEN 'order_date is in the future'
    WHEN store_id_ok IS NULL OR store_id_ok NOT IN (SELECT store_id FROM stores) THEN 'unknown store'
    WHEN product_id_ok IS NULL OR product_id_ok NOT IN (SELECT product_id FROM products) THEN 'unknown product'
    WHEN customer_id_ok IS NULL OR customer_id_ok NOT IN (SELECT customer_id FROM customers) THEN 'unknown customer'
    WHEN quantity_ok IS NULL OR quantity_ok <= 0 THEN 'quantity is not a whole number above zero'
    WHEN unit_price_ok IS NULL OR unit_price_ok <= 0 THEN 'unit_price is not a price above zero'
    WHEN returned_ok IS NULL THEN 'returned is not true or false'
END AS reason
FROM typed
"""

# Compare each good row with the order we already have, or with the first time the file mentions it.
# An order may come back later with returned = true. Any other difference is suspicious.
DECIDE = """
CREATE OR REPLACE TEMP TABLE decided AS
WITH good AS (
    SELECT order_id_ok AS order_id, order_date_ok AS order_date, store_id_ok AS store_id,
           product_id_ok AS product_id, customer_id_ok AS customer_id, quantity_ok AS quantity,
           unit_price_ok AS unit_price, returned_ok AS returned, line,
           row_number() OVER (PARTITION BY order_id_ok ORDER BY line) AS mention
    FROM checked WHERE reason IS NULL
), compared AS (
    SELECT good.*, known.order_id IS NOT NULL AS is_known, known.returned AS known_returned,
           (good.order_date, good.store_id, good.product_id, good.customer_id, good.quantity, good.unit_price)
         = (known.order_date, known.store_id, known.product_id, known.customer_id, known.quantity, known.unit_price) AS same,
           first.line IS NOT NULL AS same_as_first
    FROM good
    LEFT JOIN sales AS known USING (order_id)
    LEFT JOIN good AS first ON first.mention = 1 AND first.order_id = good.order_id
        AND (first.order_date, first.store_id, first.product_id, first.customer_id, first.quantity, first.unit_price, first.returned)
          = (good.order_date, good.store_id, good.product_id, good.customer_id, good.quantity, good.unit_price, good.returned)
)
SELECT *, CASE
    WHEN mention > 1 AND same_as_first THEN 'repeat'
    WHEN mention > 1 THEN 'conflict'
    WHEN NOT is_known THEN 'new'
    WHEN NOT same THEN 'conflict'
    WHEN returned AND NOT known_returned THEN 'now returned'
    ELSE 'repeat'
END AS decision
FROM compared
"""


class LoadError(Exception):
    """The file cannot be loaded. The database was not changed by it."""


@dataclass
class Report:
    file_name: str
    rows: int = 0
    added: int = 0
    now_returned: int = 0
    repeated: int = 0
    quarantined: int = 0
    problem: str = ""  # Why nothing was loaded, when the file was skipped or refused.

    def __str__(self) -> str:
        if self.problem:
            return f"{self.file_name}: {self.problem}"
        return (f"{self.file_name}: {self.rows} rows, {self.added} added, {self.now_returned} marked as returned, "
                f"{self.repeated} already known, {self.quarantined} in quarantine")


def read_file(con: duckdb.DuckDBPyConnection, file: Path) -> None:
    """Copy the file into the table "raw", and lines with a broken shape into "reject_errors"."""
    with open(file, newline="", encoding="utf-8-sig") as text:
        header = next(csv.reader(text), [])
    if header != COLUMNS:
        raise LoadError("refused, the column names are not the expected ones")
    con.execute("DROP TABLE IF EXISTS reject_errors; DROP TABLE IF EXISTS reject_scans")
    columns = ", ".join(f"trim({name}) AS {name}" for name in COLUMNS)
    types = {name: "VARCHAR" for name in COLUMNS}
    con.execute(f"""CREATE OR REPLACE TEMP TABLE raw AS
        SELECT row_number() OVER () AS line, {columns}
        FROM read_csv($file, header = true, delim = ',', quote = '"', columns = {types},
                      auto_detect = false, store_rejects = true, rejects_limit = 0)""", {"file": str(file)})


def save_quarantine(con: duckdb.DuckDBPyConnection, file: Path, folder: Path) -> int:
    """Write the bad rows with the reason to a CSV file, so a person can look at them and repair them."""
    original = ", ".join(f"raw.{name}" for name in COLUMNS)
    empty = ", ".join("NULL" for _ in COLUMNS)
    rows = con.execute(f"""
        SELECT reason, {original.replace("raw.", "")}, NULL AS broken_line FROM checked WHERE reason IS NOT NULL
        UNION ALL
        SELECT 'order_id is already used by a different order', {original}, NULL
        FROM decided JOIN raw USING (line) WHERE decision = 'conflict'
        UNION ALL
        SELECT DISTINCT 'the line has the wrong number of values', {empty}, trim(csv_line, chr(13) || chr(10)) FROM reject_errors
    """).fetchall()
    if rows:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / file.name, "w", newline="", encoding="utf-8") as text:
            writer = csv.writer(text)
            writer.writerow(["reason", *COLUMNS, "broken_line"])
            writer.writerows(rows)
    return len(rows)


def load_file(con: duckdb.DuckDBPyConnection, file: Path, quarantine: Path = QUARANTINE) -> Report:
    """Check one file and load its good rows. Loading the same file again changes nothing."""
    con.execute(CREATE_LOADED_FILES)
    file_hash = hashlib.sha256(file.read_bytes()).hexdigest()
    if con.execute("SELECT 1 FROM loaded_files WHERE file_hash = ?", [file_hash]).fetchone():
        return Report(file.name, problem="skipped, this file was already loaded")

    report = Report(file.name)
    try:
        read_file(con, file)
    except (LoadError, UnicodeDecodeError, duckdb.Error) as error:
        report.problem = str(error) if isinstance(error, LoadError) else "refused, the file cannot be read"
        return report
    con.execute(CHECK_ROWS, {"first_day": FIRST_DAY, "last_day": date.today()})
    con.execute(DECIDE)
    count = dict(con.execute("SELECT decision, count(*) FROM decided GROUP BY decision").fetchall())
    broken_lines = con.execute("SELECT count(DISTINCT line) FROM reject_errors").fetchone()[0]
    report.rows = con.execute("SELECT count(*) FROM raw").fetchone()[0] + broken_lines
    report.added, report.now_returned = count.get("new", 0), count.get("now returned", 0)
    report.repeated = count.get("repeat", 0)
    report.quarantined = save_quarantine(con, file, quarantine)
    if report.rows >= MIN_ROWS_TO_JUDGE and report.quarantined > MAX_BAD_SHARE * report.rows:
        report.problem = f"refused, {report.quarantined} of {report.rows} rows are bad"
        return report

    con.execute(f"INSERT INTO sales SELECT {', '.join(COLUMNS)} FROM decided WHERE decision = 'new' ORDER BY line")
    con.execute("UPDATE sales SET returned = true WHERE order_id IN "
                "(SELECT order_id FROM decided WHERE decision = 'now returned')")
    con.execute("INSERT INTO loaded_files (file_hash, file_name, rows, added, now_returned, repeated, quarantined) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", [file_hash, file.name, report.rows, report.added,
                                                 report.now_returned, report.repeated, report.quarantined])
    return report


@contextmanager
def new_version(db_file: Path, start_empty: bool = False):
    """Work on a copy, and switch to it only when everything went well. The app never sees a half-written file."""
    with open(db_file.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # A second load waits here, so two loads never mix.
        copy = db_file.with_suffix(".new")
        copy.unlink(missing_ok=True)
        try:
            if not start_empty:
                shutil.copy(db_file, copy)
            with duckdb.connect(str(copy)) as con:
                yield con
            os.replace(copy, db_file)  # One single step: readers get the old file or the new one.
        finally:
            copy.unlink(missing_ok=True)
            copy.with_name(copy.name + ".wal").unlink(missing_ok=True)


def load_files(files: list[Path], db_file: Path = DB_FILE, quarantine: Path = QUARANTINE) -> list[Report]:
    if not files:
        return []
    with new_version(db_file) as con:
        before = con.execute("SELECT count(*) FROM sales").fetchone()[0]
        reports = [load_file(con, file, quarantine) for file in files]
        after = con.execute("SELECT count(*) FROM sales").fetchone()[0]
        if after != before + sum(report.added for report in reports if not report.problem):
            raise LoadError("the number of orders does not add up, so the old database stays")
    return reports


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", nargs="?", type=Path, default=INCOMING)
    parser.add_argument("--every", type=int, metavar="SECONDS", help="keep looking for new files")
    options = parser.parse_args()
    seen = set()
    while True:
        # Files still being written end in .part, so they are not picked up too early.
        files = [file for file in sorted(options.folder.glob("*.csv"))
                 if (file.name, file.stat().st_mtime_ns) not in seen]
        seen |= {(file.name, file.stat().st_mtime_ns) for file in files}
        for report in load_files(files):
            print(report, flush=True)
        if not options.every:
            if not files:
                print(f"No files in {options.folder}")
            return
        time.sleep(options.every)


if __name__ == "__main__":
    main()

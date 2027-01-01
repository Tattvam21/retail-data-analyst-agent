"""Prove that normal queries work and unsafe queries are blocked."""

import duckdb
import pytest

from src.database import safe_sql
from src.database.safe_sql import UnsafeQueryError, run_safe_query


@pytest.mark.parametrize("sql, expected", [
    ("SELECT count(*) FROM sales", [(60,)]),
    ("SELECT region, sum(quantity * unit_price) FROM sales JOIN stores USING (store_id) "
     "WHERE NOT returned GROUP BY region", [("West", 5900)]),
    ("WITH r AS (SELECT count(*) AS n FROM sales WHERE returned) SELECT n FROM r", [(1,)]),
    ("SELECT customer_id, segment FROM customer_segments", [(1, "Student")]),
    ("SELECT 'please DELETE this' FROM stores", [("please DELETE this",)]),
])
def test_normal_queries_work(db_file, sql, expected):
    assert run_safe_query(sql, db_file).rows == expected


@pytest.mark.parametrize("sql", [
    # Changing data
    "DELETE FROM sales",
    "DROP TABLE sales",
    "UPDATE sales SET quantity = 1",
    "INSERT INTO stores VALUES (2, 'Delhi', 'North')",
    "SELECT 1; DROP TABLE sales",
    "WITH d AS (DELETE FROM sales RETURNING *) SELECT * FROM d",
    # Reading private customer details
    "SELECT email FROM customers",
    "SELECT * FROM main.customers",
    "SELECT (SELECT max(email) FROM customers)",
    "SELECT city FROM stores UNION SELECT email FROM customers",
    "SELECT * FROM query_table('customers')",
    "SUMMARIZE customers",
    # Hiding the private table behind a WITH name
    "WITH x AS (SELECT * FROM customers), customers AS (SELECT 1) SELECT * FROM x",
    # Reading files, websites and settings
    "SELECT * FROM read_csv('data/raw/customers.csv')",
    "SELECT * FROM 'data/raw/customers.csv'",
    "SELECT * FROM 'https://example.com/data.csv'",
    "COPY sales TO 'copy.csv'",
    "ATTACH 'other.duckdb'",
    "SELECT getenv('HOME')",
    # Not a query
    "",
    "hello there",
])
def test_unsafe_queries_are_blocked(db_file, sql):
    with pytest.raises(UnsafeQueryError):
        run_safe_query(sql, db_file)


def test_at_most_50_rows(db_file):
    result = run_safe_query("SELECT * FROM sales", db_file)
    assert len(result.rows) == 50
    assert result.more_rows


def test_slow_query_is_stopped(db_file, monkeypatch):
    monkeypatch.setattr(safe_sql, "MAX_SECONDS", 0.2)
    slow = "SELECT count(*) FROM " + ", ".join(f"sales s{i}" for i in range(6))
    slow += " WHERE s0.order_id + s1.order_id + s2.order_id < s3.order_id * s4.order_id - s5.order_id"
    with pytest.raises(duckdb.InterruptException):
        run_safe_query(slow, db_file)


@pytest.mark.parametrize("sql", [
    "DELETE FROM sales",
    "SELECT * FROM read_csv('README.md')",
    "SET enable_external_access = true",
])
def test_database_is_locked_without_the_checker(db_file, sql):
    """The second lock: DuckDB refuses these even if our check is skipped."""
    with safe_sql.open_read_only(db_file) as con, pytest.raises(duckdb.Error):
        con.execute(sql)

"""Check one SQL query, then run it safely. The agent may only use this file."""

import threading
from dataclasses import dataclass
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

DB_FILE = Path(__file__).parents[2] / "data" / "retail.duckdb"
APPROVED_TABLES = {"customers", "sales", "products", "stores", "customer_segments"}
MAX_ROWS = 50
MAX_SECONDS = 10


class UnsafeQueryError(Exception):
    """The query breaks a safety rule, so it was not run."""


@dataclass
class QueryResult:
    sql: str
    columns: list[str]
    rows: list[tuple]
    more_rows: bool  # True when the full result had more than MAX_ROWS rows.


def check_query(sql: str) -> str:
    """Return a clean copy of the query, or raise UnsafeQueryError."""
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="duckdb") if s]
    except SqlglotError as error:
        raise UnsafeQueryError("The SQL could not be read.") from error

    if len(statements) != 1:
        raise UnsafeQueryError("Send exactly one query.")
    query = statements[0]
    if not isinstance(query, exp.Query):
        raise UnsafeQueryError("Only SELECT queries are allowed.")
    # Look inside too: a DELETE can hide in the middle of a SELECT.
    for part in query.find_all(exp.DML, exp.DDL, exp.Command, exp.Into):
        if not isinstance(part, exp.Query):
            raise UnsafeQueryError("Only SELECT queries are allowed.")

    check_tables(query)
    check_functions(query)
    return query.sql(dialect="duckdb")


def find_cte_names(query: exp.Expression) -> set[str]:
    """Names of temporary results made by WITH. SQL calls each one a CTE."""
    return {cte.alias.lower() for cte in query.find_all(exp.CTE)}


def check_tables(query: exp.Expression) -> None:
    cte_names = find_cte_names(query)
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier) or table.db or table.catalog:
            raise UnsafeQueryError("Use only plain names of approved tables.")
        name = table.name.lower()
        if name not in APPROVED_TABLES | cte_names:
            raise UnsafeQueryError(f"Table '{name}' is not approved.")


def check_functions(query: exp.Expression) -> None:
    # sqlglot knows the common functions. Unknown ones may be risky.
    for function in query.find_all(exp.Anonymous):
        raise UnsafeQueryError(f"Function '{function.name}' is not approved.")


def check_cte_names(sql: str, con: duckdb.DuckDBPyConnection) -> None:
    # Without this, a CTE called "customers" could hide the private table.
    found = con.execute("SELECT table_name FROM duckdb_tables() "
                        "UNION SELECT view_name FROM duckdb_views()").fetchall()
    database_names = {name.lower() for (name,) in found}
    clash = find_cte_names(sqlglot.parse_one(sql, dialect="duckdb")) & database_names
    if clash:
        raise UnsafeQueryError(f"Rename the WITH result '{min(clash)}'.")


def open_read_only(db_file: Path) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(db_file), read_only=True)
    con.execute("SET enable_external_access = false")  # No files or websites.
    con.execute("SET lock_configuration = true")  # These settings cannot be undone.
    return con


def run_safe_query(sql: str, db_file: Path = DB_FILE) -> QueryResult:
    """Check the query, run it, and return at most MAX_ROWS rows."""
    clean_sql = check_query(sql)
    with open_read_only(db_file) as con:
        check_cte_names(clean_sql, con)

        timer = threading.Timer(MAX_SECONDS, con.interrupt)
        timer.start()
        try:
            result = con.execute(clean_sql)
            columns = [column[0] for column in result.description]
            rows = result.fetchmany(MAX_ROWS + 1)
        finally:
            timer.cancel()
    return QueryResult(clean_sql, columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS)

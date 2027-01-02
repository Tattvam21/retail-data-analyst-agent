"""Shared by all tests."""

import os

import duckdb
import pytest

from src.database.build_database import CREATE_SAFE_VIEW, CREATE_TABLES

os.environ["LANGSMITH_TRACING"] = "false"  # Tests must never send anything to LangSmith. This wins over .env.


@pytest.fixture
def db_file(tmp_path):
    """A tiny database, so the tests never touch the real one."""
    path = tmp_path / "test.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute(CREATE_TABLES)
        con.execute(CREATE_SAFE_VIEW)
        con.execute("INSERT INTO stores VALUES (1, 'Pune', 'West')")
        con.execute("INSERT INTO products VALUES (1, 'Earbuds', 'Audio', 100)")
        con.execute("INSERT INTO customers VALUES (1, 'Asha', 'asha@example.com', 'Student')")
        con.execute("INSERT INTO sales SELECT i, DATE '2025-10-01', 1, 1, 1, 1, 100, i = 1 "
                    "FROM range(1, 61) AS t(i)")
    return path

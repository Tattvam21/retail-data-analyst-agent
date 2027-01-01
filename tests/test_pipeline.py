"""Test the receiving desk for sales files with a tiny database."""

import csv

import duckdb
import pytest

from src.pipeline import load_sales
from src.pipeline.load_sales import COLUMNS, LoadError, load_files, new_version

GOOD = ["100", "2026-05-01", "1", "1", "1", "2", "99.50", "False"]


@pytest.fixture
def load(db_file, tmp_path):
    """Write rows to a CSV file and load it. Returns the report."""
    def write_and_load(*rows, name="new.csv", header=COLUMNS):
        file = tmp_path / name
        with open(file, "w", newline="") as text:
            csv.writer(text).writerows([header, *rows])
        return load_files([file], db_file, tmp_path / "quarantine")[0]
    return write_and_load


def change(**values):
    return [values.get(name, value) for name, value in zip(COLUMNS, GOOD)]


def ask(db_file, sql):
    with duckdb.connect(str(db_file), read_only=True) as con:
        return con.execute(sql).fetchall()


def quarantine(tmp_path, name="new.csv"):
    with open(tmp_path / "quarantine" / name, newline="") as text:
        return [(row["reason"], row["order_id"]) for row in csv.DictReader(text)]


def test_good_row_is_loaded_exactly(load, db_file):
    assert load(GOOD).added == 1
    found = ask(db_file, "SELECT CAST(COLUMNS(*) AS TEXT) FROM sales WHERE order_id = 100")[0]
    assert found == ("100", "2026-05-01", "1", "1", "1", "2", "99.50", "false")


def test_same_file_twice_adds_nothing(load, db_file):
    load(GOOD)
    assert "already loaded" in load(GOOD, name="other_name.csv").problem
    assert ask(db_file, "SELECT count(*) FROM sales") == [(61,)]


def test_same_order_in_another_file_adds_nothing(load, db_file):
    load(GOOD)
    report = load(GOOD, change(order_id="101"))
    assert (report.added, report.repeated, report.quarantined) == (1, 1, 0)
    assert ask(db_file, "SELECT count(*) FROM sales") == [(62,)]


@pytest.mark.parametrize("bad, reason", [
    ({"order_id": ""}, "missing id"),
    ({"customer_id": " "}, "missing id"),
    ({"order_id": "12a"}, "order_id is not a number"),
    ({"order_date": "01/05/2026"}, "order_date cannot be read"),
    ({"order_date": "2026-02-30"}, "order_date cannot be read"),
    ({"order_date": "2025-09-30"}, "order_date is too early"),
    ({"order_date": "2999-01-01"}, "order_date is in the future"),
    ({"store_id": "9"}, "unknown store"),
    ({"product_id": "9"}, "unknown product"),
    ({"customer_id": "9"}, "unknown customer"),
    ({"quantity": "0"}, "quantity is not a whole number above zero"),
    ({"quantity": "1.5"}, "quantity is not a whole number above zero"),
    ({"unit_price": "-5"}, "unit_price is not a price above zero"),
    ({"unit_price": "free"}, "unit_price is not a price above zero"),
    ({"returned": "maybe"}, "returned is not true or false"),
])
def test_bad_row_goes_to_quarantine(load, tmp_path, bad, reason):
    report = load(GOOD, change(**{"order_id": "101", **bad}))
    assert (report.rows, report.added, report.quarantined) == (2, 1, 1)
    assert quarantine(tmp_path) == [(reason, bad.get("order_id", "101"))]


def test_cut_off_and_too_long_lines_are_not_lost(load, tmp_path):
    report = load(GOOD, ["101", "2026-05-01"], [*change(order_id="102"), "extra"])
    assert (report.rows, report.added, report.quarantined) == (3, 1, 2)
    with open(tmp_path / "quarantine" / "new.csv", newline="") as text:
        assert {row["broken_line"][:3] for row in csv.DictReader(text)} == {"101", "102"}


def test_order_number_used_by_a_different_order(load, db_file, tmp_path):
    load(GOOD)
    assert load(change(quantity="9"), name="b.csv").quarantined == 1
    assert quarantine(tmp_path, "b.csv") == [("order_id is already used by a different order", "100")]
    assert ask(db_file, "SELECT quantity FROM sales WHERE order_id = 100") == [(2,)]


def test_order_twice_in_one_file(load):
    report = load(GOOD, GOOD, change(quantity="9"))
    assert (report.added, report.repeated, report.quarantined) == (1, 1, 1)


def test_order_is_returned_later_and_stays_returned(load, db_file):
    load(GOOD)
    assert load(change(returned="True"), name="b.csv").now_returned == 1
    assert load(GOOD, change(order_id="101"), name="old_news.csv").repeated == 1
    assert ask(db_file, "SELECT returned FROM sales WHERE order_id = 100") == [(True,)]


def test_mostly_bad_file_is_refused(load, db_file):
    rows = [change(order_id=str(n), store_id="9" if n % 2 else "1") for n in range(200, 320)]
    assert "refused, 60 of 120 rows are bad" in load(*rows).problem
    assert ask(db_file, "SELECT count(*) FROM sales") == [(60,)]


def test_wrong_columns_are_refused_and_the_next_file_still_loads(load, db_file, tmp_path):
    assert "column names" in load(GOOD, header=COLUMNS[::-1]).problem
    assert load(GOOD, name="b.csv").added == 1


def test_app_keeps_the_old_database_when_a_load_crashes(db_file, monkeypatch, tmp_path):
    with pytest.raises(RuntimeError):
        with new_version(db_file) as con:
            con.execute("DELETE FROM sales")
            raise RuntimeError("power cut")
    assert ask(db_file, "SELECT count(*) FROM sales") == [(60,)]
    assert not db_file.with_suffix(".new").exists()


def test_database_stays_when_the_count_is_wrong(load, db_file, monkeypatch):
    monkeypatch.setattr(load_sales, "load_file",
                        lambda con, file, folder: load_sales.Report(file.name, added=5))
    with pytest.raises(LoadError):
        load(GOOD)
    assert ask(db_file, "SELECT count(*) FROM sales") == [(60,)]


def test_reading_works_during_a_load(db_file):
    with new_version(db_file) as con:
        con.execute("DELETE FROM sales")
        assert ask(db_file, "SELECT count(*) FROM sales") == [(60,)]
    assert ask(db_file, "SELECT count(*) FROM sales") == [(0,)]

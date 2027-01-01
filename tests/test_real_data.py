"""Test the rules for the real UK shop data with a tiny made-up workbook."""

import csv
import zipfile
from datetime import datetime

import duckdb
import pytest

from src.pipeline import load_real_data
from src.pipeline.load_real_data import COLUMNS, load
from src.pipeline.load_sales import LoadError

DAY = datetime(2010, 12, 1, 8, 26)
ROW = [536365.0, "85123A", "WHITE HEART", 6.0, DAY, 2.55, 17850.0, "United Kingdom"]


def change(**values):
    names = ["invoice", "code", "description", "quantity", "day", "price", "customer", "country"]
    return [values.get(name, value) for name, value in zip(names, ROW)]


@pytest.fixture
def load_rows(tmp_path, monkeypatch):
    """Load the given rows, one list for each sheet. Returns the counts and a function that asks the database."""
    source, db_file = tmp_path / "data.zip", tmp_path / "real.duckdb"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("data.xlsx", b"")

    def run(*sheets, header=COLUMNS):
        class Workbook:  # Stands in for the Excel reader.
            sheet_names = [f"Sheet {number}" for number in range(len(sheets))]

            def get_sheet_by_name(self, name, load_merged_cells):
                self.rows = [header, *sheets[self.sheet_names.index(name)]]
                return self

            def to_python(self):
                return self.rows

        class Reader:
            from_filelike = staticmethod(lambda file: Workbook())

        monkeypatch.setattr(load_real_data, "CalamineWorkbook", Reader)
        counts = load(source, db_file, tmp_path / "quarantine.csv")

        def ask(sql):
            with duckdb.connect(str(db_file), read_only=True) as con:
                return con.execute(sql).fetchall()
        return counts, ask
    return run


def enough_good_rows(how_many=40):
    """Fillers, so a single bad row does not make the whole file look wrong."""
    return [change(invoice=540000.0 + number) for number in range(how_many)]


def test_row_is_loaded_exactly(load_rows):
    _, ask = load_rows([ROW])
    assert ask("SELECT CAST(COLUMNS(*) AS TEXT) FROM real_sales") == [
        ("536365", "85123A", "WHITE HEART", "6", "2010-12-01 08:26:00", "2.550", "17850", "United Kingdom",
         "false", "true")]


def test_days_in_both_sheets_count_once(load_rows):
    counts, _ = load_rows([ROW, change(code=22423.0)], [ROW, change(code="71053")])
    assert (counts["loaded"], counts["in both sheets"], counts["repeated in one sheet"]) == (3, 1, 0)


def test_repeat_in_one_sheet_is_found_when_only_capitals_and_spaces_differ(load_rows):
    counts, _ = load_rows([ROW, change(code="85123a", description="WHITE HEART ")])
    assert (counts["loaded"], counts["repeated in one sheet"]) == (1, 1)


def test_one_order_can_have_many_products(load_rows):
    _, ask = load_rows([ROW, change(code="71053"), change(code="84406B")])
    assert ask("SELECT count(*), count(DISTINCT invoice) FROM real_sales") == [(3, 1)]


def test_guest_orders_are_kept(load_rows):
    _, ask = load_rows([change(customer="")])
    assert ask("SELECT customer_id FROM real_sales") == [(None,)]


def test_cancelled_order_lowers_the_total(load_rows):
    _, ask = load_rows([ROW, change(invoice="C536379", quantity=-2.0)])
    assert ask("SELECT sum(quantity * unit_price)::DOUBLE, count(*) FILTER (returned) FROM real_sales") == [(10.2, 1)]


@pytest.mark.parametrize("code, is_product", [
    (85048.0, True), ("15056BL", True), ("DCGS0058", True), ("PADS", True),
    ("POST", False), ("M", False), ("AMAZONFEE", False), ("gift_0001_20", False)])
def test_products_and_other_charges(load_rows, code, is_product):
    _, ask = load_rows([change(code=code)])
    assert ask("SELECT is_product FROM real_sales") == [(is_product,)]


@pytest.mark.parametrize("bad, reason", [
    ({"invoice": "A563185", "code": "B"}, "accounting correction, not a sale"),
    ({"invoice": "hello"}, "order number has an unknown form"),
    ({"invoice": ""}, "missing order or product code"),
    ({"code": "TEST001"}, "test product"),
    ({"day": ""}, "date is missing or out of range"),
    ({"day": datetime(2031, 1, 1)}, "date is missing or out of range"),
    ({"quantity": 1.5}, "quantity is not a whole number"),
    ({"quantity": -5.0, "price": 0.0}, "stock correction, nobody bought it"),
    ({"invoice": "C496350"}, "cancelled order with a plus quantity"),
    ({"price": 0.0}, "price is not above zero"),
    ({"price": "free"}, "price is not above zero"),
    ({"customer": "x12"}, "customer number cannot be read"),
    ({"country": ""}, "missing country"),
])
def test_bad_row_goes_to_quarantine(load_rows, tmp_path, bad, reason):
    counts, _ = load_rows([*enough_good_rows(), change(**bad)])
    assert (counts["loaded"], counts["reasons"]) == (40, [(reason, 1)])
    with open(tmp_path / "quarantine.csv", newline="") as text:
        assert [row["reason"] for row in csv.DictReader(text)] == [reason]


def test_problem_files_keep_the_old_database(load_rows):
    _, ask = load_rows([ROW])
    with pytest.raises(LoadError, match="rows are bad"):
        load_rows([*enough_good_rows(5), change(price=0.0)])
    with pytest.raises(LoadError, match="expected columns"):
        load_rows([ROW], header=COLUMNS[::-1])
    assert ask("SELECT count(*) FROM real_sales") == [(1,)]


def test_loading_twice_gives_the_same_result(load_rows):
    first, _ = load_rows([ROW, change(code="71053")])
    second, ask = load_rows([ROW, change(code="71053")])
    assert first == second and ask("SELECT count(*) FROM real_sales") == [(2,)]

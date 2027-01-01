"""Prove that a quarter without a year means the latest complete one."""

from datetime import date

from src.agents.fiscal_dates import fiscal_years, latest_quarters


def test_latest_complete_quarters():
    assert latest_quarters(date(2025, 10, 1), date(2026, 12, 31)) == {
        "Q1": (date(2026, 10, 1), date(2026, 12, 31)),
        "Q2": (date(2026, 1, 1), date(2026, 3, 31)),
        "Q3": (date(2026, 4, 1), date(2026, 6, 30)),
        "Q4": (date(2026, 7, 1), date(2026, 9, 30)),
    }


def test_unfinished_quarter_is_not_used():
    quarters = latest_quarters(date(2025, 10, 1), date(2026, 12, 30))
    assert quarters["Q1"] == (date(2025, 10, 1), date(2025, 12, 31))


def test_quarter_missing_from_the_data_is_left_out():
    assert list(latest_quarters(date(2025, 10, 1), date(2026, 1, 15))) == ["Q1"]


def test_fiscal_year_starts_in_october():
    assert fiscal_years(date(2025, 10, 1), date(2026, 12, 31)) == {
        "FY26": (date(2025, 10, 1), date(2026, 9, 30)),
        "FY27": (date(2026, 10, 1), date(2027, 9, 30)),
    }

"""Prove that quarters without a year, and words such as "last month", get the right dates."""

from datetime import date

import pytest

from src.agents.fiscal_dates import describe_dates, fiscal_years, latest_quarters, times_from_today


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


@pytest.mark.parametrize("today, name, start, end", [
    (date(2027, 1, 2), "yesterday", date(2027, 1, 1), date(2027, 1, 1)),
    (date(2027, 1, 2), "last month", date(2026, 12, 1), date(2026, 12, 31)),
    (date(2027, 1, 2), "last quarter", date(2026, 10, 1), date(2026, 12, 31)),
    (date(2027, 1, 2), "the last 7 days", date(2026, 12, 26), date(2027, 1, 1)),
    (date(2027, 1, 2), "this year, FY27", date(2026, 10, 1), date(2027, 1, 2)),
    (date(2027, 1, 2), "last year, FY26", date(2025, 10, 1), date(2026, 9, 30)),
    (date(2028, 3, 31), "last month", date(2028, 2, 1), date(2028, 2, 29)),  # February has 29 days in 2028.
    (date(2027, 5, 31), "last quarter", date(2027, 1, 1), date(2027, 3, 31)),
    (date(2026, 10, 1), "this year, FY27", date(2026, 10, 1), date(2026, 10, 1)),
    (date(2026, 9, 30), "last year, FY25", date(2024, 10, 1), date(2025, 9, 30)),
    (date(2027, 1, 1), "yesterday", date(2026, 12, 31), date(2026, 12, 31)),
])
def test_words_such_as_last_month(today, name, start, end):
    assert times_from_today(today)[name] == (start, end)


def test_ai_is_told_when_the_data_is_missing_or_not_complete(db_file):
    """The test orders are all from 1 October 2025."""
    note = describe_dates(db_file, today=date(2025, 11, 5))
    assert "Today is 2025-11-05." in note
    assert "- this month: 2025-11-01 to 2025-11-05. There is no data" in note
    assert "- last month: 2025-10-01 to 2025-10-31. Use the days up to 2025-10-01" in note

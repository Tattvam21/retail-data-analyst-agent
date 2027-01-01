"""Prove that invented numbers are found and honest ones are allowed."""

import pytest

from src.agents.number_check import unknown_numbers

FACTS = 'FY26: 2025-10-01 to 2026-09-30. rows: [["North", "8005590.70", 0.1511], ["West", "7581822.00", 0.04]]'


@pytest.mark.parametrize("answer", [
    "North: 8,005,590.70 rupees",
    "North sold about 8 million rupees, or 80.06 lakh",
    "The return rate is 15.1%",
    "From 1 October 2025 to 30 September 2026",
    "1. North 2. West",
    "No numbers here",
])
def test_honest_numbers_are_allowed(answer):
    assert unknown_numbers(answer, FACTS, row_count=2) == []


@pytest.mark.parametrize("answer, unknown", [
    ("North: 8,005,591.70 rupees", ["8005591.70"]),
    ("The return rate is 16.4%", ["16.4"]),
    ("North and West sold 15,587,412.70 together", ["15587412.70"]),
])
def test_invented_numbers_are_found(answer, unknown):
    assert unknown_numbers(answer, FACTS, row_count=2) == unknown

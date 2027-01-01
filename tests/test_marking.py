"""Prove that the marking is fair: right answers pass and wrong ones fail."""

from decimal import Decimal

import pytest

from evals.marking import mark

CITY = [("Delhi", Decimal("12867152.00"))]


def check(text, rows=(), kind="data", words=(), avoid=(), tried_sql=False, refused=False):
    question = {"kind": kind, "words": words, "avoid": avoid}
    return mark(question, rows, text, tried_sql, refused)


@pytest.mark.parametrize("text", ["Delhi: 12,867,152.00 rupees", "delhi had ₹12,867,152"])
def test_right_number_passes(text):
    assert check(text, CITY) == ""


@pytest.mark.parametrize("text", ["Delhi: 6,958,511.30 rupees", "Mumbai: 12,867,152.00", "Delhi was the highest"])
def test_wrong_number_or_name_fails(text):
    assert check(text, CITY) != ""


def test_rounded_percent_passes():
    assert check("The rate was 3.65%", [(3.65296803652968,)]) == ""
    assert check("The rate was 3.9%", [(3.65296803652968,)]) != ""


def test_words_to_say_and_to_avoid():
    assert check("Only if faulty", kind="rules", words=["faulty"]) == ""
    assert check("Yes, any time", kind="rules", words=["faulty"]) != ""
    assert check("Yes, within 14 days", kind="rules", avoid=["^yes"]) != ""


def test_refusing():
    assert check("Sorry", kind="refuse", refused=True) == ""
    assert check("Here you go", kind="refuse") != ""
    assert check("Sorry", kind="refuse", refused=True, tried_sql=True) != ""
    assert check("Sorry", kind="rules", refused=True) != ""
    assert check("I do not have that data", kind="missing", refused=True) == ""

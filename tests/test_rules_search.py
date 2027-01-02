"""Prove that the right company rule is found for a question."""

import pytest

from src.retrieval.rules_search import load_rules, search_rules


def test_every_rule_has_a_title_and_text():
    rules = load_rules()
    assert len(rules) == 8
    assert all(rule.title and len(rule.text.splitlines()) > 1 for rule in rules)


@pytest.mark.parametrize("question, expected", [
    ("What is Q1?", "fiscal_calendar"),
    ("When does FY26 start?", "fiscal_calendar"),
    ("Can I return opened earbuds?", "returns_policy"),
    ("What this shop is about", "about_the_shop"),
    ("What does this company sell?", "about_the_shop"),
])
def test_best_match(question, expected):
    assert search_rules(question)[0].name == expected


@pytest.mark.parametrize("question, expected", [
    ("What were net sales in Q1 of FY26, by region?", "net_sales"),
    ("What were net sales in Q1 of FY26, by region?", "fiscal_calendar"),
    ("Which product has the highest return rate?", "return_rate"),
    ("How much does a typical order bring in?", "average_order_value"),
    ("When will I get my money back?", "refunds"),
    ("Can I send this back after three weeks?", "returns_policy"),
    ("Revenue before taking away returns", "gross_sales"),
])
def test_rule_is_in_the_top_3(question, expected):
    assert expected in [rule.name for rule in search_rules(question)]

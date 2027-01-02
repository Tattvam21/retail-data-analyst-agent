"""Test the simple return-risk model and its scores."""

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import average_precision_score

from src.model.return_risk import (PRACTICE_START, gain, get_orders, make_simple_model, points, score, pr_auc, simple_guesses)
from src.model.return_statistics import TEST_START


@pytest.fixture(scope="module")
def past():
    return get_orders(pd.Timestamp("2000-01-01").date(), PRACTICE_START)


@pytest.fixture(scope="module")
def practice():
    return get_orders(PRACTICE_START, TEST_START)


@pytest.fixture(scope="module")
def model(past):
    return make_simple_model().fit(past, past["returned"])


def test_learning_and_exam_do_not_share_orders(past, practice):
    everything = get_orders(pd.Timestamp("2000-01-01").date(), TEST_START)
    assert len(past) + len(practice) == len(everything)
    assert len(past) > 3 * len(practice) > 0


def test_perfect_and_useless_chances_get_the_right_score():
    returned = np.array([True] * 10 + [False] * 90)
    perfect = score(returned, returned.astype(float))
    assert (perfect.pr_auc, perfect.error, perfect.found) == (1.0, 0.0, 1.0)
    assert score(returned, np.full(100, 0.1)).pr_auc == pytest.approx(0.13, abs=0.03)  # Near the share of returns.


def test_pr_auc_matches_the_usual_formula_without_ties():
    rng = np.random.default_rng(1)
    returned, chance = rng.random(500) < 0.1, rng.random(500)
    assert pr_auc(returned, chance, rng) == pytest.approx(average_precision_score(returned, chance))


def test_a_rule_with_many_ties_is_scored_fairly():
    """Only the group matters, so tiny extra differences must not look like an improvement."""
    rng = np.random.default_rng(1)
    rule = np.where(rng.random(20_000) < 0.1, 0.14, 0.04)
    returned = rng.random(20_000) < rule
    low, high = gain(returned, rule + rng.random(20_000) * 0.01, rule)
    assert low < 0 < high


def test_gain_sees_a_clear_winner_and_a_draw():
    rng = np.random.default_rng(1)
    returned = rng.random(1000) < 0.1
    good, noise = returned + rng.random(1000), rng.random(1000)
    assert gain(returned, good, noise)[0] > 0
    assert gain(returned, noise, good)[1] < 0
    assert gain(returned, noise, noise) == pytest.approx((0, 0))


def test_model_finds_the_earbuds_and_gives_realistic_chances(model, past):
    assert points(model)[0][0] == "product Wireless Earbuds"
    chance = model.predict_proba(past)[:, 1]
    for group in (past["product"] == "Wireless Earbuds", past["product"] != "Wireless Earbuds"):
        assert chance[group].mean() == pytest.approx(past[group]["returned"].mean(), abs=0.01)


def test_model_does_not_use_the_answer(model, practice):
    flipped = practice.assign(returned=~practice["returned"])
    assert (model.predict_proba(practice) == model.predict_proba(flipped)).all()


def test_model_accepts_a_product_it_never_saw(model, practice):
    new = practice.head(1).assign(product="Drone")
    assert 0 < model.predict_proba(new)[0, 1] < 0.2


def test_simple_guesses_come_from_old_orders_only(past, practice):
    guesses = simple_guesses(past, practice)
    assert guesses["Same chance for everyone"][0] == past["returned"].mean()
    assert len(set(guesses["Earbuds or not"])) == 2

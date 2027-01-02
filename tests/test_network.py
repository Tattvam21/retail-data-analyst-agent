"""Test the PyTorch network."""

from datetime import date

import numpy as np
import pytest
import torch

from src.model.network import ReturnNetwork
from src.model.return_risk import PRACTICE_START, gain, get_orders, make_simple_model
from src.model.return_statistics import TEST_START


@pytest.fixture(scope="module")
def past():
    return get_orders(date(2000, 1, 1), PRACTICE_START)


@pytest.fixture(scope="module")
def practice():
    return get_orders(PRACTICE_START, TEST_START)


@pytest.fixture(scope="module")
def network(past):
    return ReturnNetwork().fit(past, past["returned"])


def test_network_finds_the_earbuds_and_gives_realistic_chances(network, past):
    chance = network.predict_proba(past)[:, 1]
    for group in (past["product"] == "Wireless Earbuds", past["product"] != "Wireless Earbuds"):
        assert chance[group].mean() == pytest.approx(past[group]["returned"].mean(), abs=0.02)


def test_network_learns_a_combination_that_the_simple_model_cannot(past, practice):
    """Risky: some products in the North and South, the others in the East and West. One fact alone says nothing."""
    rng = np.random.default_rng(1)
    some = sorted(past["product"].unique())[:5]

    def invent(orders):
        risky = orders["region"].isin(["North", "South"]) == orders["product"].isin(some)
        return orders.assign(returned=rng.random(len(orders)) < np.where(risky, 0.4, 0.03))
    old, new = invent(past), invent(practice)
    chances = [model.fit(old, old["returned"]).predict_proba(new)[:, 1] for model in (ReturnNetwork(), make_simple_model())]
    low, _ = gain(new["returned"].to_numpy(), *chances)
    assert low > 0.1


def test_same_seed_gives_the_same_network(network, past, practice):
    before = torch.random.get_rng_state()
    again = ReturnNetwork().fit(past, past["returned"])
    assert (again.predict_proba(practice) == network.predict_proba(practice)).all()
    assert torch.equal(before, torch.random.get_rng_state())  # Nothing else in the program is changed.


def test_network_does_not_change_while_predicting(network, practice):
    one_by_one = [network.predict_proba(practice[n:n + 1])[0, 1] for n in range(5)]
    assert one_by_one == pytest.approx(network.predict_proba(practice)[:5, 1], abs=1e-6)


def test_network_accepts_a_product_it_never_saw(network, practice):
    chance = network.predict_proba(practice.head(1).assign(product="Drone"))
    assert 0 < chance[0, 1] < 0.3 and chance.sum() == pytest.approx(1)

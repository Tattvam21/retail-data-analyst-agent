"""Test the final exam's code. These tests use the practice exam, so the final one stays closed."""

import numpy as np

from src.model.final_exam import NETWORK, SIMPLE, choose, take_exam
from src.model.return_risk import PRACTICE_START, show_exam
from src.model.return_statistics import TEST_START


def test_rule_takes_the_network_only_when_it_is_clearly_better():
    rng = np.random.default_rng(1)
    returned = rng.random(2000) < 0.05
    good, noise = returned + rng.random(2000), rng.random(2000)
    assert choose(returned, {SIMPLE: noise, NETWORK: good}) == NETWORK
    assert choose(returned, {SIMPLE: good, NETWORK: noise}) == SIMPLE
    assert choose(returned, {SIMPLE: noise, NETWORK: noise}) == SIMPLE  # A draw.


def test_exam_scores_every_model_on_every_order(capsys):
    past, exam, chances = take_exam(PRACTICE_START, TEST_START)
    assert list(chances)[-2:] == [SIMPLE, NETWORK]
    assert all(len(chance) == len(exam) and ((0 < chance) & (chance < 1)).all() for chance in chances.values())
    show_exam(past, exam, chances)
    printed = capsys.readouterr().out
    assert f"{len(exam):,} newer orders" in printed and "PyTorch network against Simple model" in printed

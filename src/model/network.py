"""A small neural network in PyTorch for the same question: how likely is this order to be returned?

    uv run python -m src.model.network

It gets the same facts, the same old orders and the same practice exam as the simple model.
"""

from datetime import date

import numpy as np
import pandas as pd
import torch
from torch import nn

from src.model.return_risk import (PRACTICE_START, get_orders, make_simple_model, prepare_facts, show_exam,
                                   simple_guesses)
from src.model.return_statistics import TEST_START

JUDGES = 16  # Each one looks at all the facts in its own way. A last one combines them.
BATCH = 256  # It learns from this many orders at a time.
MAX_ROUNDS = 200  # One round looks at every order once.
PATIENCE = 15  # Stop after this many rounds without any progress.
WATCH_SHARE = 0.2  # The newest part of the old orders. It shows when to stop learning.


class ReturnNetwork:
    """Used like the scikit-learn model: fit, then predict_proba."""

    def __init__(self, seed: int = 42):
        self.seed = seed

    def fit(self, orders: pd.DataFrame, returned: pd.Series) -> "ReturnNetwork":
        """First find out how many rounds are enough, then learn from all old orders with that number."""
        cut = round(len(orders) * (1 - WATCH_SHARE))  # The orders are sorted from old to new.
        self.rounds = self._learn(orders[:cut], returned[:cut], MAX_ROUNDS, orders[cut:], returned[cut:])
        self._learn(orders, returned, self.rounds)
        return self

    def predict_proba(self, orders: pd.DataFrame) -> np.ndarray:
        """Two columns, like scikit-learn: the chance of keeping the order, and the chance of returning it."""
        self.network.eval()
        with torch.no_grad():
            chance = torch.sigmoid(self.network(self._facts(orders))).squeeze(1).double().numpy()
        return np.column_stack([1 - chance, chance])

    def _facts(self, orders: pd.DataFrame) -> torch.Tensor:
        return torch.tensor(self.prepare.transform(orders), dtype=torch.float32)

    def _learn(self, orders, returned, rounds, watch=None, watch_returned=None) -> int:
        """Learn for some rounds. With orders to watch, return the round that was best on them."""
        random = torch.Generator().manual_seed(self.seed)
        self.prepare = prepare_facts().fit(orders)
        facts, answers = self._facts(orders), as_answers(returned)
        with torch.random.fork_rng(devices=[]):  # The fixed seed does not change randomness elsewhere.
            torch.manual_seed(self.seed)
            self.network = nn.Sequential(nn.Linear(facts.shape[1], JUDGES), nn.ReLU(), nn.Linear(JUDGES, 1))
        # How wrong the chances are. Being sure and wrong costs the most.
        mistake = nn.BCEWithLogitsLoss()
        # Changes the network a little after each batch. Weight decay keeps the numbers small, against overlearning.
        teacher = torch.optim.AdamW(self.network.parameters(), lr=0.003, weight_decay=0.01)

        best, best_round = float("inf"), 1
        for number in range(1, rounds + 1):
            self.network.train()
            for batch in torch.randperm(len(facts), generator=random).split(BATCH):
                teacher.zero_grad()
                mistake(self.network(facts[batch]), answers[batch]).backward()
                teacher.step()
            if watch is not None:
                self.network.eval()
                with torch.no_grad():
                    now = mistake(self.network(self._facts(watch)), as_answers(watch_returned)).item()
                if now < best:
                    best, best_round = now, number
                elif number - best_round >= PATIENCE:
                    break
        return best_round


def as_answers(returned: pd.Series) -> torch.Tensor:
    return torch.tensor(returned.to_numpy(dtype=np.float32)).unsqueeze(1)


def main() -> None:
    past = get_orders(date(2000, 1, 1), PRACTICE_START)
    practice = get_orders(PRACTICE_START, TEST_START)
    simple = make_simple_model().fit(past, past["returned"])
    network = ReturnNetwork().fit(past, past["returned"])
    show_exam(past, practice, simple_guesses(past, practice) | {
        "Simple model": simple.predict_proba(practice)[:, 1],
        "PyTorch network": network.predict_proba(practice)[:, 1]})
    size = sum(numbers.numel() for numbers in network.network.parameters())
    print(f"\nThe network has {size} numbers to learn, and stopped after {network.rounds} rounds.")


if __name__ == "__main__":
    main()

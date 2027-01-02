"""The final exam for both models, on orders that no model and no decision has used before.

    uv run python -m src.model.final_exam

The rule was written down before the exam was opened: the simple model is used, unless the network is clearly better.
It is faster, smaller and easier to explain. "Clearly" means that the whole 95% range of the gain is above zero.
"""

from datetime import date

import numpy as np

from src.model.network import ReturnNetwork
from src.model.return_risk import gain, get_orders, make_simple_model, show_exam, simple_guesses
from src.model.return_statistics import TEST_START

FIRST_ORDER = date(2000, 1, 1)  # Long before the shop opened, so nothing is left out.
TEST_END = date(2027, 1, 1)
SIMPLE, NETWORK = "Simple model", "PyTorch network"


def choose(returned: np.ndarray, chances: dict[str, np.ndarray]) -> str:
    low, _ = gain(returned, chances[NETWORK], chances[SIMPLE])
    return NETWORK if low > 0 else SIMPLE


def take_exam(exam_start: date, exam_end: date):
    """Both models learn from every order before the exam. Returns the old orders, the exam and the chances."""
    past, exam = get_orders(FIRST_ORDER, exam_start), get_orders(exam_start, exam_end)
    chances = simple_guesses(past, exam)
    for name, model in [(SIMPLE, make_simple_model()), (NETWORK, ReturnNetwork())]:
        chances[name] = model.fit(past, past["returned"]).predict_proba(exam)[:, 1]
    return past, exam, chances


def main() -> None:
    past, exam, chances = take_exam(TEST_START, TEST_END)
    show_exam(past, exam, chances)
    print(f"\nThe winner by the rule: {choose(exam['returned'].to_numpy(dtype=bool), chances)}")


if __name__ == "__main__":
    main()

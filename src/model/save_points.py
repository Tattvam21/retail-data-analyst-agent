"""Let the winning model learn from all orders, and save its points for the API.

    uv run python -m src.model.save_points

The final exam showed how good this way of learning is. The model in the app may also learn from the exam orders.
"""

import json
from pathlib import Path

import pandas as pd

from src.model.final_exam import FIRST_ORDER, TEST_END
from src.model.return_points import POINTS_FILE
from src.model.return_risk import NUMBERS, WORDS, get_orders, make_simple_model


def to_points(orders: pd.DataFrame) -> dict:
    model = make_simple_model().fit(orders, orders["returned"])
    words, numbers = (model[0].named_transformers_[name] for name in ("words", "numbers"))
    points = iter(model[-1].coef_[0].tolist())  # In this order: every value of every word, then the numbers.
    return {
        "learned_from_orders": len(orders),
        "usual_chance": float(orders["returned"].mean()),
        "start": float(model[-1].intercept_[0]),
        "words": {name: {value: next(points) for value in values} for name, values in zip(WORDS, words.categories_)},
        "numbers": {name: {"points": next(points), "average": float(average), "spread": float(spread),
                           "lowest": float(orders[name].min()), "highest": float(orders[name].max())}
                    for name, average, spread in zip(NUMBERS, numbers.mean_, numbers.scale_)},
    }


def main(points_file: Path = POINTS_FILE) -> None:
    points = to_points(get_orders(FIRST_ORDER, TEST_END))
    points_file.write_text(json.dumps(points, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Learned from {points['learned_from_orders']:,} orders. Saved: {points_file.name}")


if __name__ == "__main__":
    main()

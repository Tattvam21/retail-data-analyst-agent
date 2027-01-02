"""Use the finished return-risk model. It is only a list of points, so the API needs no machine learning tools.

save_points.py writes the file return_points.json.
"""

import json
from functools import lru_cache
from math import exp
from pathlib import Path

POINTS_FILE = Path(__file__).with_name("return_points.json")


class UnknownFactError(ValueError):
    """The model never learned about this value, so any chance would be invented."""


@lru_cache
def load_points() -> dict:
    return json.loads(POINTS_FILE.read_text(encoding="utf-8"))


def return_chance(facts: dict, model: dict | None = None) -> float:
    """Add up the points of an order, then turn the total into a chance between 0 and 1."""
    model = model or load_points()
    total = model["start"]
    for name, points in model["words"].items():
        if facts[name] not in points:
            raise UnknownFactError(f"Unknown {name}: choose one of {', '.join(points)}.")
        total += points[facts[name]]
    for name, number in model["numbers"].items():
        if not number["lowest"] <= facts[name] <= number["highest"]:
            raise UnknownFactError(f"The model only knows a {name} from {number['lowest']:g} to {number['highest']:g}.")
        total += number["points"] * (facts[name] - number["average"]) / number["spread"]
    return 1 / (1 + exp(-total))

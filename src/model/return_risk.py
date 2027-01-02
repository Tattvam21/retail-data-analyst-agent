"""Estimate how likely an order is to be returned, with a simple model.

    uv run python -m src.model.return_risk

The model learns from older orders and takes a practice exam on the next 3 months.
The orders from TEST_START on are the final exam. They stay closed until every model is finished.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from src.database.safe_sql import DB_FILE
from src.model.return_statistics import TEST_START

PRACTICE_START = date(2026, 7, 1)
# The month is left out. With one year of data, the model meets July for the first time after it has learned.
WORDS = ["product", "region", "segment"]  # Each value gets its own points.
NUMBERS = ["unit_price", "quantity"]  # These get points for each step up.
RESAMPLES = 1_000

# Only facts that are known when the order is placed.
GET_ORDERS = """
SELECT product_name AS product, region, segment,
       CAST(unit_price AS DOUBLE) AS unit_price, CAST(quantity AS DOUBLE) AS quantity, returned
FROM sales JOIN products USING (product_id) JOIN stores USING (store_id) JOIN customer_segments USING (customer_id)
WHERE order_date >= $first AND order_date < $until
ORDER BY order_id
"""


@dataclass
class Score:
    """How good the chances are. For pr_auc, higher is better. For error, lower is better."""
    pr_auc: float  # Do the real returns come first, when the riskiest orders are at the top of the list?
    low: float  # With other orders from the same shop, pr_auc would probably be between low and high.
    high: float
    error: float  # How far the chances are from what happened (the Brier score).
    found: float  # Part of all returns found by checking only the riskiest 10% of orders.


def get_orders(first: date, until: date, db_file: Path = DB_FILE) -> pd.DataFrame:
    with duckdb.connect(str(db_file), read_only=True) as con:
        return con.execute(GET_ORDERS, {"first": first, "until": until}).df()


def make_simple_model() -> Pipeline:
    """Logistic regression: every fact adds or takes away points, and the total becomes a chance."""
    return make_pipeline(prepare_facts(), LogisticRegression(max_iter=1_000))


def prepare_facts() -> ColumnTransformer:
    """Turn the facts of an order into numbers. Every model uses the same ones."""
    return ColumnTransformer([
        ("words", OneHotEncoder(handle_unknown="ignore", sparse_output=False), WORDS),  # A value it never saw gets no points.
        ("numbers", StandardScaler(), NUMBERS),  # Puts prices and pieces on the same scale.
    ])


def pr_auc(returned: np.ndarray, chance: np.ndarray, rng: np.random.Generator) -> float:
    """Go down the list from the riskiest order. At each real return, which part of the list so far was returned?

    Orders with the same chance are put in random order. The usual formula counts them as one block, which
    gives a simple rule with only two chances a lower score than it deserves.
    """
    riskiest_first = np.lexsort((rng.random(len(chance)), -chance))
    hits = returned[riskiest_first]
    return float((np.cumsum(hits) / np.arange(1, len(hits) + 1))[hits].mean())


def score(returned: np.ndarray, chance: np.ndarray, seed: int = 42) -> Score:
    rng = np.random.default_rng(seed)
    tries = []
    for _ in range(RESAMPLES):  # Draw the same number of orders again and again, and score each draw.
        pick = rng.integers(0, len(returned), len(returned))
        if returned[pick].any():
            tries.append(pr_auc(returned[pick], chance[pick], rng))
    low, high = np.percentile(tries, [2.5, 97.5])
    usual = np.mean([pr_auc(returned, chance, rng) for _ in range(200)])  # Many random orders, so ties do not matter.
    riskiest = np.lexsort((rng.random(len(chance)), -chance))[:round(len(chance) / 10)]
    return Score(float(usual), low, high, float(np.mean((chance - returned) ** 2)),
                 returned[riskiest].sum() / returned.sum())


def gain(returned: np.ndarray, chance: np.ndarray, other: np.ndarray, seed: int = 42) -> tuple[float, float]:
    """How much higher is the pr_auc of "chance" than of "other"? The 95% range, on the same draws for both.

    If the range includes zero, we cannot say that one is better.
    """
    rng = np.random.default_rng(seed)
    gains = []
    for _ in range(RESAMPLES):
        pick = rng.integers(0, len(returned), len(returned))
        if returned[pick].any():
            gains.append(pr_auc(returned[pick], chance[pick], rng) - pr_auc(returned[pick], other[pick], rng))
    low, high = np.percentile(gains, [2.5, 97.5])
    return float(low), float(high)


def simple_guesses(past: pd.DataFrame, new: pd.DataFrame) -> dict[str, np.ndarray]:
    """Two guesses without a model. A model is only useful when it is better than these."""
    earbuds = past["product"] == "Wireless Earbuds"
    rates = past[earbuds]["returned"].mean(), past[~earbuds]["returned"].mean()
    return {"Same chance for everyone": np.full(len(new), past["returned"].mean()),
            "Earbuds or not": np.where(new["product"] == "Wireless Earbuds", *rates)}


def points(model: Pipeline) -> list[tuple[str, float]]:
    """The points the model learned, the strongest first. Words are compared with the average of their kind."""
    names, values = model[0].get_feature_names_out(), model[-1].coef_[0]
    table = pd.DataFrame({"name": names, "value": values})
    kinds = table["name"].str.extract(f"^words__({'|'.join(WORDS)})_")[0]
    table["value"] -= table.groupby(kinds)["value"].transform("mean").fillna(0)
    table["name"] = table["name"].str.split("__").str[1].str.replace("_", " ")
    return sorted(table.itertuples(index=False, name=None), key=lambda pair: -abs(pair[1]))


def show_exam(past: pd.DataFrame, exam: pd.DataFrame, chances: dict[str, np.ndarray]) -> None:
    """Print the scores. Each model is also compared with the one before it in the list."""
    returned = exam["returned"].to_numpy(dtype=bool)
    print(f"Learned from {len(past):,} orders. Exam: {len(exam):,} newer orders, {returned.sum()} returned.\n")
    print(f"{'':<26}{'PR-AUC':>8}{'95% range':>16}{'Error':>9}{'Found in top 10%':>18}")
    for name, chance in chances.items():
        s = score(returned, chance)
        print(f"{name:<26}{s.pr_auc:>8.3f}{f'{s.low:.3f} to {s.high:.3f}':>16}{s.error:>9.4f}{s.found:>18.0%}")

    print("\nIs it better? The gain in PR-AUC, 95% range:")
    names = list(chances)
    for name, other in zip(names[2:], names[1:]):  # The first guess is only there to show what "no skill" means.
        low, high = gain(returned, chances[name], chances[other])
        answer = "better" if low > 0 else "worse" if high < 0 else "no clear winner"
        print(f"  {name} against {other}: {low:+.3f} to {high:+.3f} ({answer})")

    print("\nAre the chances realistic?")
    earbuds = (exam["product"] == "Wireless Earbuds").to_numpy()
    for group_name, group in [("Earbuds", earbuds), ("Other products", ~earbuds)]:
        says = ", ".join(f"{name} {chances[name][group].mean():.1%}" for name in names[2:])
        print(f"  {group_name}: really returned {returned[group].mean():.1%}. Chances: {says}")


def main() -> None:
    past = get_orders(date(2000, 1, 1), PRACTICE_START)
    practice = get_orders(PRACTICE_START, TEST_START)
    model = make_simple_model().fit(past, past["returned"])
    chances = simple_guesses(past, practice) | {"Simple model": model.predict_proba(practice)[:, 1]}
    show_exam(past, practice, chances)
    print("\nStrongest points:")
    for name, value in points(model)[:6]:
        print(f"  {name:<30}{value:+.2f}")


if __name__ == "__main__":
    main()

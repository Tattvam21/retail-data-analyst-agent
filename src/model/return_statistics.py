"""Which groups of orders are really returned more often, and which gaps are only luck?

    uv run python -m src.model.return_statistics

Only orders before TEST_START are used. The newer ones are kept aside, to test the models fairly later.
"""

from dataclasses import dataclass
from datetime import date
from math import sqrt
from pathlib import Path

import duckdb
import numpy as np

from src.database.safe_sql import DB_FILE

TEST_START = date(2026, 10, 1)
SHUFFLES = 100_000
LUCK_LIMIT = 0.05  # The usual limit: luck alone may fool us in 5 of 100 whole reports.

COUNT_GROUPS = """
WITH orders AS (
    SELECT returned, product_name AS product, region, segment, quantity
    FROM sales JOIN products USING (product_id) JOIN stores USING (store_id) JOIN customer_segments USING (customer_id)
    WHERE order_date < $test_start
), groups AS (
    SELECT 'product' AS kind, product AS name, returned FROM orders
    UNION ALL SELECT 'region', region, returned FROM orders
    UNION ALL SELECT 'customer group', segment, returned FROM orders
    UNION ALL SELECT 'pieces', CAST(quantity AS TEXT), returned FROM orders
)
SELECT kind, name, count(*), count(*) FILTER (returned) FROM groups GROUP BY kind, name ORDER BY kind, name
"""


@dataclass
class Gap:
    """One group compared with all other orders."""
    kind: str
    name: str
    orders: int
    rate: float
    other_rate: float
    low: float  # The real gap is probably between low and high.
    high: float
    luck: float  # How often luck alone makes a gap this big somewhere in the report.

    @property
    def is_real(self) -> bool:
        return self.luck < LUCK_LIMIT


def chance_of_luck(returns: int, orders: int, all_returns: int, all_orders: int, rng: np.random.Generator) -> float:
    """Deal the returns to the orders at random, many times. How often is the gap at least as big as the real one?

    Shuffling every order and then counting the returns in the group gives a "hypergeometric" number.
    NumPy can draw that number directly, which is the same thing but much faster.
    """
    shuffled = rng.hypergeometric(all_returns, all_orders - all_returns, orders, size=SHUFFLES)
    expected = orders * all_returns / all_orders
    as_big = np.sum(np.abs(shuffled - expected) >= abs(returns - expected) - 1e-9)
    return float((as_big + 1) / (SHUFFLES + 1))  # Never exactly zero, because we did not try every shuffle.


def rate_range(returns: int, orders: int) -> tuple[float, float]:
    """The range that holds the true return rate with 95% confidence (Wilson's formula)."""
    z = 1.96
    rate = returns / orders
    middle = (rate + z**2 / (2 * orders)) / (1 + z**2 / orders)
    half = z * sqrt(rate * (1 - rate) / orders + z**2 / (4 * orders**2)) / (1 + z**2 / orders)
    return middle - half, middle + half


def gap_range(returns: int, orders: int, other_returns: int, other_orders: int) -> tuple[float, float]:
    """The range that holds the true gap between two groups with 95% confidence (Newcombe's formula)."""
    a, b = returns / orders, other_returns / other_orders
    (a_low, a_high), (b_low, b_high) = rate_range(returns, orders), rate_range(other_returns, other_orders)
    return a - b - sqrt((a - a_low)**2 + (b_high - b)**2), a - b + sqrt((a_high - a)**2 + (b - b_low)**2)


def find_gaps(db_file: Path = DB_FILE, seed: int = 42) -> list[Gap]:
    """Compare every group with all other orders. The least lucky gap comes first."""
    with duckdb.connect(str(db_file), read_only=True) as con:
        groups = con.execute(COUNT_GROUPS, {"test_start": TEST_START}).fetchall()
    rng = np.random.default_rng(seed)
    all_orders = sum(orders for kind, _, orders, _ in groups if kind == "region")  # Each order has exactly one region.
    all_returns = sum(returns for kind, _, _, returns in groups if kind == "region")
    gaps = []
    for kind, name, orders, returns in groups:
        others = all_orders - orders, all_returns - returns
        if not others[0]:
            continue  # This group is every order, so there is nothing to compare it with.
        luck = chance_of_luck(returns, orders, all_returns, all_orders, rng)
        low, high = gap_range(returns, orders, others[1], others[0])
        # The more groups we look at, the easier one of them stands out by luck. So multiply by their number.
        gaps.append(Gap(kind, name, orders, returns / orders, others[1] / others[0], low, high, min(1.0, luck * len(groups))))
    return sorted(gaps, key=lambda gap: (gap.luck, -abs(gap.rate - gap.other_rate)))


def main() -> None:
    gaps = find_gaps()
    print(f"Orders before {TEST_START}. Each group is compared with all other orders, {SHUFFLES:,} shuffles each.\n")
    print(f"{'Group':<34}{'Orders':>7}{'Returned':>10}{'Others':>8}{'Gap in points (95%)':>23}{'Luck':>10}  Answer")
    for gap in gaps:
        luck = "under 0.1%" if gap.luck < 0.001 else f"{gap.luck:.0%}"
        size = f"{100 * gap.low:+.1f} to {100 * gap.high:+.1f}"
        print(f"{gap.kind + ': ' + gap.name:<34}{gap.orders:>7,}{gap.rate:>10.1%}{gap.other_rate:>8.1%}{size:>23}{luck:>10}"
              f"  {'REAL' if gap.is_real else 'could be luck'}")


if __name__ == "__main__":
    main()

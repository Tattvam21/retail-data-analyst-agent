"""Test the check that tells a real gap from luck."""

import shutil

import duckdb
import numpy as np
import pytest

from src.database.safe_sql import DB_FILE
from src.model.return_statistics import chance_of_luck, find_gaps, gap_range, rate_range


@pytest.fixture
def shop(tmp_path):
    """A copy of the shop database that a test may change."""
    copy = tmp_path / "shop.duckdb"
    shutil.copy(DB_FILE, copy)

    def change(sql):
        with duckdb.connect(str(copy)) as con:
            con.execute(sql)
        return copy
    return change


def test_ranges_match_published_examples():
    # Newcombe (1998): 81 of 263, and 56 of 70 against 48 of 80.
    assert rate_range(81, 263) == pytest.approx((0.2553, 0.3662), abs=0.0001)
    assert gap_range(56, 70, 48, 80) == pytest.approx((0.0524, 0.3339), abs=0.0001)


def test_luck_matches_shuffling_by_hand():
    rng = np.random.default_rng(1)
    cards = np.array([True] * 30 + [False] * 170)  # 30 returns in 200 orders. The group has 40 orders, 10 returned.
    counts = np.array([rng.permutation(cards)[:40].sum() for _ in range(20_000)])
    by_hand = np.mean(np.abs(counts - 6) >= 4)
    assert chance_of_luck(10, 40, 30, 200, rng) == pytest.approx(by_hand, abs=0.01)


def test_only_the_earbuds_gap_is_real():
    gaps = find_gaps()
    assert [gap.name for gap in gaps if gap.is_real] == ["Wireless Earbuds"]
    assert gaps[0].low < 0.10 < gaps[0].high  # The data was made with 14% against 4%.


def test_no_pattern_means_no_real_gap(shop):
    # Every 20th order is returned, whatever was sold.
    db_file = shop("UPDATE sales SET returned = (order_id % 20 = 0)")
    assert [gap.name for gap in find_gaps(db_file) if gap.is_real] == []


def test_newer_orders_are_not_used(shop):
    before = find_gaps()
    db_file = shop("UPDATE sales SET returned = true WHERE order_date >= '2026-10-01'")
    assert find_gaps(db_file) == before

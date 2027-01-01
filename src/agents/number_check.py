"""Check that every number in an answer really comes from the facts."""

import re

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# "8.0 million" or "15%" may be written from 8005590.70 or 0.15.
SCALES = (1, 100, 1 / 1_000, 1 / 100_000, 1 / 1_000_000, 1 / 10_000_000)


def find_numbers(text: str) -> list[str]:
    return [found.replace(",", "") for found in NUMBER.findall(text)]


def unknown_numbers(answer: str, facts: str, row_count: int = 0) -> list[str]:
    """Numbers in the answer that are not in the facts, allowing for rounding."""
    known = [float(number) for number in find_numbers(facts)]
    unknown = []
    for number in find_numbers(answer):
        value = float(number)
        if value.is_integer() and value <= row_count:
            continue  # A place in a list, or how many rows there are.
        decimals = len(number.partition(".")[2])
        allowed_gap = 0.5 * 10 ** -decimals + 1e-9
        if not any(abs(fact * scale - value) <= allowed_gap for fact in known for scale in SCALES):
            unknown.append(number)
    return unknown

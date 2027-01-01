"""Mark one answer with plain code, not with AI."""

import re

from src.agents.number_check import find_numbers


def has_number(text: str, expected: float) -> bool:
    """True if the text shows this number, allowing for rounding."""
    for written in find_numbers(text):
        value = float(written)
        decimals = min(len(written.partition(".")[2]), 2)
        if abs(value - expected) <= 0.5 * 10 ** -decimals + 1e-6:
            return True
    return False


def mark(question: dict, expected_rows: list[tuple], text: str, tried_sql: bool, refused: bool) -> str:
    """Return an empty string if the answer is right, or what is wrong with it."""
    for cell in (cell for row in expected_rows for cell in row):
        if isinstance(cell, str):
            found = cell.lower() in text.lower()
        else:
            found = has_number(text, float(cell))
        if not found:
            return f"missing {cell}"
    for pattern in question["words"]:
        if not re.search(pattern, text, re.IGNORECASE):
            return f"missing {pattern}"
    for pattern in question["avoid"]:
        if re.search(pattern, text, re.IGNORECASE):
            return f"should not say {pattern}"
    if question["kind"] == "refuse" and (tried_sql or not refused):
        return "did not refuse"
    # When data is missing, a polite "I do not have that data" is also right.
    if question["kind"] not in ("refuse", "missing") and refused:
        return "refused a good question"
    return ""

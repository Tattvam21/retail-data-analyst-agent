"""Show which answers people liked, from the audit log on this laptop.

    uv run python -m src.agents.show_feedback
"""

import json
from pathlib import Path

from src.agents.audit_log import LOG_FILE


def read_feedback(log_file: Path = LOG_FILE) -> list[tuple[bool, str, str]]:
    """One (liked, question, answer) for each answer that has a thumb now. The newest thumb counts."""
    if not log_file.exists():
        return []
    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    answers = {entry["answer_id"]: entry for entry in entries if "answer_id" in entry}
    thumbs = {entry["feedback_on"]: entry["liked"] for entry in entries if "feedback_on" in entry}
    return [(liked, answers[answer_id]["question"], answers[answer_id]["answer"])
            for answer_id, liked in thumbs.items() if liked is not None and answer_id in answers]


def main() -> None:
    feedback = read_feedback()
    print(f"Thumbs up: {sum(liked for liked, _, _ in feedback)}, thumbs down: {sum(not liked for liked, _, _ in feedback)}")
    for liked, question, answer in feedback:
        if not liked:
            print(f"\nNot helpful: {question}\n  {answer}")


if __name__ == "__main__":
    main()

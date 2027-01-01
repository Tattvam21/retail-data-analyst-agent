"""Save one line for each question, so every answer can be checked later."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_FILE = Path(__file__).parents[2] / "data" / "audit_log.jsonl"
LOG_FILE = Path(os.getenv("AUDIT_LOG_FILE", DEFAULT_FILE))  # Docker uses its own folder.


def save_log(entry: dict, log_file: Path = LOG_FILE) -> None:
    entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
    with open(log_file, "a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

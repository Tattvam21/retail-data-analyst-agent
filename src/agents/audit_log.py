"""Save one entry for each question, so every answer can be checked later.

On a laptop the entries go to a file. Online they go to a DynamoDB table,
because files inside a container disappear when it restarts.
"""

import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

DEFAULT_FILE = Path(__file__).parents[2] / "data" / "audit_log.jsonl"
LOG_FILE = Path(os.getenv("AUDIT_LOG_FILE", DEFAULT_FILE))  # Docker uses its own folder.


@lru_cache
def get_table(name: str):
    import boto3  # Imported here, because it is only needed online.
    return boto3.resource("dynamodb").Table(name)


def save_log(entry: dict, log_file: Path = LOG_FILE) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = json.dumps({"time": now, **entry}, ensure_ascii=False, default=str)
    table_name = os.getenv("AUDIT_TABLE")
    if not table_name:
        with open(log_file, "a", encoding="utf-8") as file:
            file.write(line + "\n")
        return
    try:
        save_online(get_table(table_name), line)
    except Exception as error:  # The user still gets the answer, and the entry is not lost.
        print(f"APP_ERROR audit log not saved in table ({error}): {line}", file=sys.stderr, flush=True)


def save_online(table, line: str) -> None:
    item = json.loads(line, parse_float=Decimal)  # DynamoDB does not accept normal decimals.
    # Entries are grouped by day. The random part keeps two entries in one second apart.
    item |= {"day": item["time"][:10], "entry_id": f"{item['time']}#{uuid4()}"}
    table.put_item(Item=item)

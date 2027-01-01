"""List the real names in the data, so the AI does not have to guess them."""

from pathlib import Path

from src.database.safe_sql import run_safe_query

# These lists are short. Never add a column with private details or thousands of values.
COLUMNS = [("products", "product_name"), ("products", "category"),
           ("stores", "city"), ("stores", "region"), ("customer_segments", "segment")]


def describe_values(db_file: Path) -> str:
    lines = []
    for table, column in COLUMNS:
        sql = f"SELECT DISTINCT {column} FROM {table} ORDER BY {column}"
        values = [value for (value,) in run_safe_query(sql, db_file).rows]
        lines.append(f"- {table}.{column}: {', '.join(values)}")
    return "\n".join(lines)

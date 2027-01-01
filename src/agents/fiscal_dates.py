"""Work out the company's fiscal dates, so the AI does not have to guess."""

from datetime import date, timedelta
from pathlib import Path

from src.database.safe_sql import run_safe_query

# The month each fiscal quarter starts in.
QUARTER_START_MONTHS = {"Q1": 10, "Q2": 1, "Q3": 4, "Q4": 7}


def quarter_end(start: date) -> date:
    if start.month == 10:
        return date(start.year, 12, 31)
    return date(start.year, start.month + 3, 1) - timedelta(days=1)


def latest_quarters(first_day: date, last_day: date) -> dict[str, tuple[date, date]]:
    """For each quarter name, the newest one that the data covers completely."""
    latest = {}
    for name, month in QUARTER_START_MONTHS.items():
        for year in range(first_day.year, last_day.year + 1):
            start = date(year, month, 1)
            end = quarter_end(start)
            if first_day <= start and end <= last_day:
                latest[name] = (start, end)
    return latest


def fiscal_years(first_day: date, last_day: date) -> dict[str, tuple[date, date]]:
    """Every fiscal year that has at least one day in the data."""
    years = {}
    for year in range(first_day.year, last_day.year + 2):
        start, end = date(year - 1, 10, 1), date(year, 9, 30)
        if start <= last_day and end >= first_day:
            years[f"FY{year % 100:02}"] = (start, end)
    return years


def describe_dates(db_file: Path) -> str:
    """A short note for the AI about the dates in the data."""
    sql = "SELECT min(order_date), max(order_date) FROM sales"
    first_day, last_day = run_safe_query(sql, db_file).rows[0]
    lines = [f"The data covers {first_day} to {last_day}.",
             "FY and fiscal year always mean these dates, even if other companies use April to March:"]
    for name, (start, end) in fiscal_years(first_day, last_day).items():
        q1 = f"{start} to {quarter_end(start)}"
        others = [f"{q} {date(end.year, month, 1)} to {quarter_end(date(end.year, month, 1))}"
                  for q, month in QUARTER_START_MONTHS.items() if q != "Q1"]
        unfinished = f" (the data stops on {last_day})" if end > last_day else ""
        lines.append(f"- {name}: {start} to {end}{unfinished}. Q1 {q1}, {', '.join(others)}")
    lines.append("If the question names a quarter but no year, use exactly these dates:")
    for name, (start, end) in latest_quarters(first_day, last_day).items():
        fiscal_year = end.year + 1 if name == "Q1" else end.year
        lines.append(f"- {name} means {name} of FY{fiscal_year % 100}: {start} to {end}")
    return "\n".join(lines)

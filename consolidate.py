"""Clean and combine the city files, and log every bad row.

Usage: python consolidate.py [--data data] [--mappings config/mappings]
Writes data/clean/costs.csv, data/clean/work_orders.csv and data/issues.csv.
"""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

PROJECT = Path(__file__).parent
DATA_DIR = PROJECT / "data"
MAPPINGS_DIR = PROJECT / "config" / "mappings"
RATES_PATH = PROJECT / "config" / "rates.json"
INPUT_FOLDERS = ["raw", "new_city"]

# Every column must be mapped and filled in
REQUIRED = {
    "costs": ["building", "month", "category", "budget", "actual"],
    "work_orders": ["id", "building", "category", "vendor", "opened", "closed", "due_days"],
}

CLEAN_COLUMNS = {
    "costs": ["city", "building", "month", "category", "currency", "budget", "actual",
              "budget_inr", "actual_inr", "source_file", "source_row"],
    "work_orders": ["id", "city", "building", "month", "category", "vendor", "opened", "closed",
                    "due_days", "days_taken", "late", "source_file", "source_row"],
}
ISSUE_COLUMNS = ["issue_id", "city", "month", "table", "source_file", "source_row", "error",
                 "column", "value", "reason", "action", "review_status", "row_text"]

LEFT_OUT = "Row left out of the clean data until the city sends a correction"
REMOVED_COPY = "Extra copy left out, first copy kept"


class RowError(Exception):
    """Raised when a row cannot be used. Holds what is wrong and where."""

    def __init__(self, error: str, column: str, value: str, reason: str):
        super().__init__(reason)
        self.details = {"error": error, "column": column, "value": value, "reason": reason}


# ---------- 1. Reading ----------

def load_mappings(folder: Path) -> list[dict]:
    """Read every city mapping in the folder."""
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.json"))]


def load_rates() -> dict:
    """Read how many rupees one unit of each currency is worth."""
    return json.loads(RATES_PATH.read_text(encoding="utf-8"))["to_inr"]


def read_table(path: Path) -> pd.DataFrame:
    """Read a CSV as plain text, so nothing is changed or guessed by pandas."""
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig",
                       skip_blank_lines=False)


def table_type(path: Path) -> str | None:
    """Work out from the file name whether it holds costs or work orders."""
    return next((table for table in REQUIRED if path.stem.lower().endswith(table)), None)


def month_from_name(path: Path) -> str:
    """Return the YYYY-MM at the start of the file name, or an empty string."""
    match = re.match(r"\d{4}-\d{2}", path.stem)
    return match.group() if match else ""


# ---------- 2. Checking single values ----------

def parse_date(text: str, pattern: str) -> datetime | None:
    """Return the date, or None if the text is not a real date in that format."""
    try:
        return datetime.strptime(text, pattern)
    except ValueError:
        return None


def parse_amount(text: str) -> float | None:
    """Return the number, or None if the text is not a plain positive amount."""
    digits = text.replace(",", "")
    return float(digits) if re.fullmatch(r"\d+(\.\d+)?", digits) else None


def need_date(row: dict, column: str, pattern: str) -> datetime:
    """Return the date in a column, or raise a RowError."""
    value = parse_date(row[column], pattern)
    if value is None:
        raise RowError("invalid_date", column, row[column], f"'{row[column]}' is not a valid date")
    return value


def need_number(row: dict, column: str) -> float:
    """Return the number in a column, or raise a RowError."""
    value = parse_amount(row[column])
    if value is None:
        raise RowError("invalid_number", column, row[column],
                       f"'{row[column]}' is not a valid amount")
    return value


# ---------- 3. Checking whole rows ----------

def check_common(row: dict, mapping: dict, seen: set) -> None:
    """Check for copies, empty cells and unknown categories, in that order."""
    values = tuple(row.values())
    if values in seen:
        raise RowError("duplicate_row", "", "", "Exact copy of an earlier row")
    seen.add(values)
    for column, value in row.items():
        if not value:
            raise RowError("missing_value", column, "", f"No value for {column}")
    if row["category"] not in mapping["categories"]:
        raise RowError("unknown_category", "category", row["category"],
                       f"'{row['category']}' is not in the city's mapping")


def clean_cost(row: dict, mapping: dict, rate: float) -> dict:
    """Turn one city cost row into our standard form, keeping the original amounts."""
    month = need_date(row, "month", mapping["month_format"])
    budget, actual = need_number(row, "budget"), need_number(row, "actual")
    return {"month": month.strftime("%Y-%m"), "currency": mapping["currency"],
            "budget": budget, "actual": actual,
            "budget_inr": round(budget * rate, 2), "actual_inr": round(actual * rate, 2)}


def clean_work_order(row: dict, mapping: dict) -> dict:
    """Turn one city work order into our standard form, and work out if it was late."""
    opened = need_date(row, "opened", mapping["date_format"])
    closed = need_date(row, "closed", mapping["date_format"])
    if closed < opened:
        raise RowError("closed_before_opened", "closed", row["closed"],
                       f"Closed on {closed:%Y-%m-%d} but opened on {opened:%Y-%m-%d}")
    due_days, days_taken = int(need_number(row, "due_days")), (closed - opened).days
    return {"id": row["id"], "vendor": row["vendor"], "month": opened.strftime("%Y-%m"),
            "opened": opened.strftime("%Y-%m-%d"), "closed": closed.strftime("%Y-%m-%d"),
            "due_days": due_days, "days_taken": days_taken, "late": days_taken > due_days}


# ---------- 4. Cleaning files and cities ----------

def make_issue(base: dict, details: dict, row_text: str) -> dict:
    """Build one line of the issues log."""
    action = REMOVED_COPY if details["error"] == "duplicate_row" else LEFT_OUT
    return {**base, **details, "action": action, "review_status": "unreviewed",
            "issue_id": f"{base['source_file']}:{base['source_row']}", "row_text": row_text}


def clean_file(path: Path, source: str, mapping: dict, rate: float, seen: set) -> tuple[list, list]:
    """Clean one file. Return its good rows and its issues."""
    table, columns = table_type(path), mapping["columns"][table_type(path)]
    raw = read_table(path)
    base = {"city": mapping["city"], "month": month_from_name(path), "table": table,
            "source_file": source}

    missing = [header for header in columns.values() if header not in raw.columns]
    if missing:
        details = {"error": "missing_column", "column": ", ".join(missing), "value": "",
                   "reason": f"File has no column called {', '.join(missing)}"}
        return [], [make_issue({**base, "source_row": 1}, details, ", ".join(raw.columns))]

    good, issues = [], []
    for row_number, cells in enumerate(raw.to_dict("records"), start=2):  # The header is row 1
        row = {ours: str(cells[theirs]).strip() for ours, theirs in columns.items()}
        if not any(row.values()):
            continue
        try:
            check_common(row, mapping, seen)
            cleaned = (clean_cost(row, mapping, rate) if table == "costs"
                       else clean_work_order(row, mapping))
        except RowError as problem:
            row_text = " | ".join(str(value) for value in cells.values())
            issues.append(make_issue({**base, "source_row": row_number}, problem.details, row_text))
            continue
        good.append({"city": mapping["city"], "building": row["building"],
                     "category": mapping["categories"][row["category"]], **cleaned,
                     "source_file": source, "source_row": row_number})
    return good, issues


def clean_city(data_dir: Path, mapping: dict, rate: float) -> tuple[dict, list]:
    """Clean every file belonging to one city."""
    good, issues = {table: [] for table in REQUIRED}, []
    seen = {table: set() for table in REQUIRED}
    for folder in INPUT_FOLDERS:
        for path in sorted((data_dir / folder / mapping["city"].lower()).glob("*.csv")):
            table = table_type(path)
            if table is None:
                print(f"Skipped {path.name}: the name must end in costs.csv or work_orders.csv")
                continue
            source = path.relative_to(data_dir).as_posix()
            rows, problems = clean_file(path, source, mapping, rate, seen[table])
            good[table] += rows
            issues += problems
    return good, issues


# ---------- 5. Saving ----------

def keep_review_status(issues: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Carry over reviews from the last run, as long as the row itself has not changed."""
    if not path.exists():
        return issues
    old = pd.read_csv(path, dtype=str, keep_default_na=False)
    reviewed = set(old.loc[old["review_status"] == "reviewed", ["issue_id", "row_text"]]
                   .itertuples(index=False, name=None))
    keys = zip(issues["issue_id"], issues["row_text"])
    issues["review_status"] = ["reviewed" if key in reviewed else "unreviewed" for key in keys]
    return issues


def unmapped_cities(data_dir: Path, mappings: list[dict]) -> list[str]:
    """List city folders that have files but no approved mapping yet."""
    known = {mapping["city"].lower() for mapping in mappings}
    return sorted(folder.name for parent in INPUT_FOLDERS for folder in (data_dir / parent).glob("*")
                  if folder.is_dir() and folder.name.lower() not in known)


def consolidate(data_dir: Path = DATA_DIR, mappings_dir: Path = MAPPINGS_DIR) -> dict:
    """Clean every mapped city, save the three output files and return a short summary."""
    mappings, rates = load_mappings(mappings_dir), load_rates()
    tables, issues = {table: [] for table in REQUIRED}, []
    for mapping in mappings:
        good, problems = clean_city(data_dir, mapping, rates[mapping["currency"]])
        issues += problems
        for table in REQUIRED:
            tables[table] += good[table]

    (data_dir / "clean").mkdir(parents=True, exist_ok=True)
    for table, rows in tables.items():
        pd.DataFrame(rows, columns=CLEAN_COLUMNS[table]).to_csv(
            data_dir / "clean" / f"{table}.csv", index=False, encoding="utf-8-sig")
    issues_path = data_dir / "issues.csv"
    log = keep_review_status(pd.DataFrame(issues, columns=ISSUE_COLUMNS), issues_path)
    log.to_csv(issues_path, index=False, encoding="utf-8-sig")

    return {"cities": [mapping["city"] for mapping in mappings],
            "costs": len(tables["costs"]), "work_orders": len(tables["work_orders"]),
            "issues": len(log), "unreviewed": int((log["review_status"] == "unreviewed").sum()),
            "cities_without_mapping": unmapped_cities(data_dir, mappings)}


def main() -> None:
    """Read the options and run the cleaning."""
    parser = argparse.ArgumentParser(description="Clean and combine the city files.")
    parser.add_argument("--data", type=Path, default=DATA_DIR)
    parser.add_argument("--mappings", type=Path, default=MAPPINGS_DIR)
    options = parser.parse_args()
    for name, value in consolidate(options.data, options.mappings).items():
        print(f"{name}: {value}")


if __name__ == "__main__":
    main()

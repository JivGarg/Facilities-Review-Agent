"""Create fake monthly city files, sample exchange rates and the answer key.

Usage: python generate_raw_inputs.py [--seed 65] [--out data]
"""

import argparse
import csv
import json
import random
import re
from datetime import date, timedelta
from pathlib import Path

YEAR = 2026
MONTHS = [6, 7, 8, 9, 10, 11]
RATES_PATH = Path(__file__).parent / "config" / "rates.json"

# Fixed sample rates: how many rupees one unit of each currency is worth
RATES_TO_INR = {"INR": 1.0, "SGD": 65.5, "AUD": 56.2, "JPY": 0.58}

# Cost category -> monthly base budget in INR, before building size and currency
BASE_BUDGETS = {"cooling": 200000, "cleaning": 120000, "security": 150000, "repairs": 80000}

# Repair trade -> who does the work, days allowed, and chance of finishing late
VENDORS = {
    "cooling": {"vendor": "CoolFix", "due_days": 2, "late_chance": 0.60},  # Planted: often late
    "plumbing": {"vendor": "PipeFix", "due_days": 3, "late_chance": 0.10},
    "electrical": {"vendor": "VoltFix", "due_days": 2, "late_chance": 0.10},
}
JOBS_PER_TRADE = 2

# Planted overspend, with extra cooling jobs in the same month that help explain it
OVERSPEND = {"city": "Gurugram", "building": "A", "category": "cooling", "month": 11}
OVERSPEND_RATIO = 1.30
EXTRA_JOBS = 6

# Each mapping turns the city's own words into our standard names.
# columns: our name -> the city's header. categories: the city's word -> our name.
CITIES = {
    "Gurugram": {
        "folder": "raw", "id_prefix": "GUR", "unknown_category": "Misc",
        "buildings": {"A": 1.0, "B": 0.8, "C": 1.2},
        "mapping": {
            "city": "Gurugram", "currency": "INR",
            "date_format": "%d/%m/%Y", "month_format": "%Y-%m",
            "columns": {
                "costs": {"building": "Building", "month": "Month", "category": "Category",
                          "budget": "Budget (INR)", "actual": "Actual (INR)"},
                "work_orders": {"id": "Job ID", "building": "Building", "category": "Trade",
                                "vendor": "Vendor", "opened": "Opened On",
                                "closed": "Closed On", "due_days": "Due Days"},
            },
            "categories": {"Cooling": "cooling", "Cleaning": "cleaning", "Security": "security",
                           "Repairs": "repairs", "Plumbing": "plumbing",
                           "Electrical": "electrical"},
        },
    },
    "Singapore": {
        "folder": "raw", "id_prefix": "SIN", "unknown_category": "Sundry",
        "buildings": {"S1": 1.5, "S2": 1.1},
        "mapping": {
            "city": "Singapore", "currency": "SGD",
            "date_format": "%d %b %Y", "month_format": "%b %Y",
            "columns": {
                "costs": {"building": "Property", "month": "Period", "category": "Cost Type",
                          "budget": "Approved Budget", "actual": "Amount Spent"},
                "work_orders": {"id": "Ticket No", "building": "Property",
                                "category": "Work Type", "vendor": "Contractor",
                                "opened": "Reported Date", "closed": "Completed Date",
                                "due_days": "SLA Days"},
            },
            "categories": {"Air-Con": "cooling", "Cleaning Services": "cleaning",
                           "Guard Services": "security", "Maintenance": "repairs",
                           "Water Works": "plumbing", "Power": "electrical"},
        },
    },
    "Sydney": {
        "folder": "raw", "id_prefix": "SYD", "unknown_category": "Other",
        "buildings": {"Y1": 1.4, "Y2": 1.0},
        "mapping": {
            "city": "Sydney", "currency": "AUD",
            "date_format": "%Y-%m-%d", "month_format": "%m/%Y",
            "columns": {
                "costs": {"building": "Site", "month": "Reporting Month",
                          "category": "Expense Line", "budget": "Forecast", "actual": "Spend"},
                "work_orders": {"id": "WO Number", "building": "Site", "category": "Service",
                                "vendor": "Supplier", "opened": "Raised", "closed": "Finished",
                                "due_days": "Target Days"},
            },
            "categories": {"HVAC": "cooling", "Janitorial": "cleaning",
                           "Security Patrol": "security", "Building Upkeep": "repairs",
                           "Pipes & Drains": "plumbing", "Electrics": "electrical"},
        },
    },
    # The "new city" whose mapping the AI will have to suggest in mapper.py
    "Tokyo": {
        "folder": "new_city", "id_prefix": "TYO", "unknown_category": "その他",
        "buildings": {"T1": 1.6, "T2": 1.2},
        "mapping": {
            "city": "Tokyo", "currency": "JPY",
            "date_format": "%Y/%m/%d", "month_format": "%Y年%m月",
            "columns": {
                "costs": {"building": "建物", "month": "対象月", "category": "費目",
                          "budget": "予算（円）", "actual": "実績（円）"},
                "work_orders": {"id": "作業番号", "building": "建物", "category": "作業種別",
                                "vendor": "業者", "opened": "受付日", "closed": "完了日",
                                "due_days": "期限日数"},
            },
            "categories": {"空調": "cooling", "清掃": "cleaning", "警備": "security",
                           "修繕": "repairs", "給排水": "plumbing", "電気": "electrical"},
        },
    },
}

# Errors planted in every city. Each one goes in a different month of that table.
ERRORS = {
    "costs": ["missing_value", "duplicate_row", "unknown_category"],
    "work_orders": ["missing_value", "duplicate_row", "unknown_category",
                    "invalid_date", "closed_before_opened"],
}


# ---------- 1. Correct records ----------

def is_overspend(city: str, building: str, category: str, month: int) -> bool:
    """Return True for the one building, category and month with the planted overspend."""
    return OVERSPEND == {"city": city, "building": building, "category": category, "month": month}


def make_costs(city: str, month: int) -> list[dict]:
    """Build one correct cost row per building and category, in the city's currency."""
    rate = RATES_TO_INR[CITIES[city]["mapping"]["currency"]]
    rows = []
    for building, size in CITIES[city]["buildings"].items():
        for category, base_budget in BASE_BUDGETS.items():
            budget = int(round(base_budget * size / rate, -1))
            ratio = random.uniform(0.92, 1.00)
            if is_overspend(city, building, category, month):
                ratio = OVERSPEND_RATIO
            rows.append({"building": building, "month": date(YEAR, month, 1),
                         "category": category, "budget": budget, "actual": round(budget * ratio)})
    return rows


def make_job(building: str, category: str, month: int) -> dict:
    """Build one correct repair job, late or on time by chance."""
    details = VENDORS[category]
    due_days = details["due_days"]
    if random.random() < details["late_chance"]:
        days_taken = due_days + random.randint(1, 5)
    else:
        days_taken = random.randint(0, due_days)
    opened = date(YEAR, month, random.randint(1, 28))
    return {"building": building, "category": category, "vendor": details["vendor"],
            "opened": opened, "closed": opened + timedelta(days=days_taken), "due_days": due_days}


def make_work_orders(city: str, month: int) -> list[dict]:
    """Build one month of correct repair jobs, numbered in the order they were opened."""
    jobs = []
    for building in CITIES[city]["buildings"]:
        for category in VENDORS:
            count = JOBS_PER_TRADE
            if is_overspend(city, building, category, month):
                count += EXTRA_JOBS
            jobs += [make_job(building, category, month) for _ in range(count)]
    jobs.sort(key=lambda job: job["opened"])
    prefix = CITIES[city]["id_prefix"]
    return [{"id": f"{prefix}-{month:02d}{number:02d}", **job}
            for number, job in enumerate(jobs, start=1)]


# ---------- 2. Writing values the city's way ----------

def format_date(value: date, pattern: str) -> str:
    """Fill in one date part at a time, because Windows rejects Japanese text in strftime."""
    return re.sub(r"%[a-zA-Z]", lambda part: value.strftime(part.group()), pattern)


def format_row(row: dict, city: str) -> dict:
    """Turn a correct row into the text the city would type."""
    mapping = CITIES[city]["mapping"]
    city_words = {ours: theirs for theirs, ours in mapping["categories"].items()}
    text = {column: str(value) for column, value in row.items()}
    text["category"] = city_words[row["category"]]
    if random.random() < 0.2:
        text["category"] = f" {text['category']} "  # Stray spaces: untidy, but not an error
    if "month" in row:
        text["month"] = format_date(row["month"], mapping["month_format"])
    for column in ("opened", "closed"):
        if column in row:
            text[column] = format_date(row[column], mapping["date_format"])
    for column in ("budget", "actual"):
        if column in row and random.random() < 0.5:
            text[column] = f"{row[column]:,}"  # Some amounts have commas, some do not
    return text


# ---------- 3. Planted errors ----------

def plan_errors(table: str) -> dict:
    """Choose which month gets which error, for one city and table."""
    months = random.sample(MONTHS, len(ERRORS[table]))
    return dict(zip(months, ERRORS[table]))


def pick_row(rows: list[dict], city: str) -> int:
    """Choose a row for an error, never one about the planted overspend."""
    allowed = [index for index, row in enumerate(rows)
               if (city, row["building"], row["category"])
               != (OVERSPEND["city"], OVERSPEND["building"], OVERSPEND["category"])]
    return random.choice(allowed)


def plant_error(error: str, index: int, rows: list[dict], lines: list[dict], city: str) -> dict:
    """Spoil one line of the file and return a note saying what was done."""
    line = lines[index]
    pattern = CITIES[city]["mapping"]["date_format"]

    if error == "duplicate_row":
        lines.insert(index + 1, dict(line))
        # The header is line 1, so row index 0 is line 2. The second copy is the bad one.
        return {"line": index + 3, "error": error, "column": None, "correct_value": None}

    if error == "missing_value":
        column, bad_text = ("actual" if "actual" in line else "vendor"), ""
    elif error == "unknown_category":
        column, bad_text = "category", CITIES[city]["unknown_category"]
    elif error == "invalid_date":
        column = random.choice(["opened", "closed"])
        bad_text = format_date(date(YEAR, 2, 1), pattern.replace("%d", "31"))  # 31 February
    elif error == "closed_before_opened":
        column = "closed"
        bad_text = format_date(rows[index]["opened"] - timedelta(days=random.randint(1, 5)), pattern)
    line[column] = bad_text
    return {"line": index + 2, "error": error, "column": column,
            "correct_value": str(rows[index][column])}


# ---------- 4. Correct totals ----------

def add_totals(totals: dict, table: str, rows: list[dict], currency: str) -> None:
    """Add one file's correct totals, using only the rows that have no error."""
    if table == "costs":
        for column in ("budget", "actual"):
            total = sum(row[column] for row in rows)
            totals[column] = total
            totals[f"{column}_inr"] = round(total * RATES_TO_INR[currency], 2)
    else:
        late = [row for row in rows if (row["closed"] - row["opened"]).days > row["due_days"]]
        totals["work_orders"] = len(rows)
        totals["late_work_orders"] = len(late)


# ---------- 5. Saving files ----------

def write_csv(path: Path, columns: dict, lines: list[dict]) -> None:
    """Write one city file. The utf-8-sig encoding lets Excel show Japanese correctly."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(columns.values())
        writer.writerows([line[column] for column in columns] for line in lines)


def write_json(path: Path, content: dict) -> None:
    """Save a dictionary as readable JSON, keeping Japanese text as it is."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=2, ensure_ascii=False), encoding="utf-8")


def save_rates() -> None:
    """Save the sample rates, unless the file is already correct."""
    content = {"note": "Fixed sample rates for the demo, not real market rates.",
               "to_inr": RATES_TO_INR}
    if not RATES_PATH.exists() or json.loads(RATES_PATH.read_text(encoding="utf-8")) != content:
        write_json(RATES_PATH, content)


def make_city_files(city: str, out: Path, answer_key: dict) -> None:
    """Write all of one city's files and record its errors and correct totals."""
    mapping = CITIES[city]["mapping"]
    plans = {table: plan_errors(table) for table in ERRORS}
    for month in MONTHS:
        totals = answer_key["correct_totals"].setdefault(city, {}).setdefault(f"{YEAR}-{month:02d}", {})
        for table, make_rows in (("costs", make_costs), ("work_orders", make_work_orders)):
            rows = make_rows(city, month)
            lines = [format_row(row, city) for row in rows]
            path = out / CITIES[city]["folder"] / city.lower() / f"{YEAR}-{month:02d}_{table}.csv"

            error = plans[table].get(month)
            if error:
                index = pick_row(rows, city)
                note = plant_error(error, index, rows, lines, city)
                answer_key["planted_errors"].append(
                    {"file": path.relative_to(out).as_posix(), **note})
                if error != "duplicate_row":
                    rows.pop(index)  # Left out of the correct totals until a person fixes it

            write_csv(path, mapping["columns"][table], lines)
            add_totals(totals, table, rows, mapping["currency"])


def main() -> None:
    """Read the options, then create the city files, rates and answer key."""
    parser = argparse.ArgumentParser(description="Create fake monthly city files.")
    # Seed 65 puts all five error types in November, which makes a good demo month
    parser.add_argument("--seed", type=int, default=65, help="same seed, same files")
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "data",
                        help="folder to write the files to")
    options = parser.parse_args()

    random.seed(options.seed)
    answer_key = {"seed": options.seed, "planted_errors": [], "correct_totals": {},
                  "tokyo_mapping": CITIES["Tokyo"]["mapping"]}
    for city in CITIES:
        make_city_files(city, options.out, answer_key)

    write_json(options.out / "answer_key.json", answer_key)
    save_rates()

    files = len(CITIES) * len(MONTHS) * len(ERRORS)
    print(f"seed {options.seed}: {files} city files, "
          f"{len(answer_key['planted_errors'])} planted errors, saved in {options.out}")


if __name__ == "__main__":
    main()

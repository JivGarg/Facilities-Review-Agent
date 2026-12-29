"""Every number in the deck, the app and the agent's answers comes from the functions here.

Each public function returns a dictionary with its results, the source rows they came from, and
how many rows with data issues were left out. A bad filter returns {"error": "..."}.
All money is in INR. Run "python metrics.py" to see an example of each function.
"""

import functools
import json
from pathlib import Path
from typing import Callable

import pandas as pd

DATA_DIR = Path(__file__).parent / "data"


class FilterError(Exception):
    """Raised when a filter value does not exist in the data."""


# ---------- 1. Helpers ----------

def returns_errors(function: Callable) -> Callable:
    """Turn a FilterError into a clear {"error": ...} result."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs) -> dict:
        try:
            return function(*args, **kwargs)
        except FilterError as problem:
            return {"error": str(problem)}
    return wrapper


def load(table: str) -> pd.DataFrame:
    """Load clean costs, clean work orders or the issues log."""
    path = DATA_DIR / "issues.csv" if table == "issues" else DATA_DIR / "clean" / f"{table}.csv"
    if not path.exists():
        raise FilterError("No clean data yet. Run consolidate.py first.")
    if table == "issues":
        return pd.read_csv(path, dtype={"month": str}, keep_default_na=False)
    return pd.read_csv(path)


def match_value(name: str, value: str, choices: list[str]) -> str:
    """Find a filter value ignoring capitals, or raise an error listing the choices."""
    for choice in choices:
        if choice.lower() == str(value).strip().lower():
            return choice
    raise FilterError(f"Unknown {name} '{value}'. Choose from: {', '.join(choices)}.")


def apply_filters(data: pd.DataFrame, filters: dict) -> tuple[pd.DataFrame, dict]:
    """Keep only the matching rows. Empty filters are ignored."""
    used = {}
    for name, value in filters.items():
        if value:
            used[name] = match_value(name, value, sorted(data[name].astype(str).unique()))
    for name, value in used.items():
        data = data[data[name] == value]
    if data.empty:
        raise FilterError(f"No data matches {used}.")
    return data, used


def source_rows(data: pd.DataFrame) -> list[dict]:
    """List the files and row numbers behind a result."""
    return [{"file": file, "rows": sorted(int(row) for row in rows)}
            for file, rows in data.groupby("source_file")["source_row"]]


def rows_left_out(table: str, filters: dict) -> dict:
    """Count bad rows left out for the same city and month. The result may be incomplete."""
    issues = load("issues")
    issues = issues[(issues["table"] == table) & (issues["error"] != "duplicate_row")]
    if filters.get("city"):
        issues = issues[issues["city"] == filters["city"]]
    if filters.get("month"):
        issues = issues[issues["month"].isin([filters["month"], ""])]
    return {"count": len(issues),
            "note": "Bad rows left out for this city and month. They may belong to any building.",
            "rows": [f"{row.source_file} row {row.source_row}: {row.reason}"
                     for row in issues.head(10).itertuples()]}


def split_groups(data: pd.DataFrame, group_by: str, allowed: list[str]) -> list[tuple[dict, pd.DataFrame]]:
    """Split the data by one or more columns, given as a comma-separated list."""
    names = [match_value("group_by", name, allowed) for name in group_by.split(",") if name.strip()]
    if not names:
        return []
    return [(dict(zip(names, values)), part) for values, part in data.groupby(names)]


def percent(part: float, whole: float) -> float | None:
    """Return part as a percentage of whole, or None when whole is zero."""
    return round(100 * float(part) / float(whole), 1) if whole else None


def spend_summary(costs: pd.DataFrame) -> dict:
    """Add up budget and actual, and the difference between them."""
    budget, actual = float(costs["budget_inr"].sum()), float(costs["actual_inr"].sum())
    return {"budget_inr": round(budget, 2), "actual_inr": round(actual, 2),
            "variance_inr": round(actual - budget, 2),
            "variance_pct": percent(actual - budget, budget)}


def late_summary(jobs: pd.DataFrame) -> dict:
    """Count jobs and late jobs."""
    late = int(jobs["late"].sum())
    return {"work_orders": len(jobs), "late": late, "late_rate_pct": percent(late, len(jobs))}


# ---------- 2. Public functions ----------

@returns_errors
def available_filters() -> dict:
    """List every city, building, month, category, trade and vendor in the data.

    Use this first when a name in the question is unclear or might not exist.
    """
    costs, jobs, issues = load("costs"), load("work_orders"), load("issues")
    buildings = costs.groupby("city")["building"].unique()
    return {"cities": sorted(costs["city"].unique()),
            "buildings": {city: sorted(names) for city, names in buildings.items()},
            "months": sorted(costs["month"].unique()),
            "cost_categories": sorted(costs["category"].unique()),
            "work_order_trades": sorted(jobs["category"].unique()),
            "vendors": sorted(jobs["vendor"].unique()),
            "issue_types": sorted(issues["error"].unique()),
            "source_rows": []}


@returns_errors
def budget_vs_actual(city: str = "", building: str = "", month: str = "", category: str = "",
                     group_by: str = "") -> dict:
    """Compare budget with actual spend in INR. A positive variance means over budget.

    Args:
        city: City name. Leave empty for all cities.
        building: Building code such as A or S1. Leave empty for all.
        month: Month as YYYY-MM. Leave empty for all months.
        category: cooling, cleaning, security or repairs. Leave empty for all.
        group_by: Optional breakdown, one or more of city, building, month, category,
            separated by commas. Groups are sorted with the most over budget first.
    """
    costs, used = apply_filters(load("costs"), {"city": city, "building": building,
                                                "month": month, "category": category})
    groups = [{**names, **spend_summary(part)} for names, part in
              split_groups(costs, group_by, ["city", "building", "month", "category"])]
    return {"filters": used, "total": spend_summary(costs),
            "groups": sorted(groups, key=lambda group: -(group["variance_pct"] or 0)),
            "rows_left_out": rows_left_out("costs", used), "source_rows": source_rows(costs)}


@returns_errors
def month_over_month_change(month: str, city: str = "", building: str = "",
                            category: str = "") -> dict:
    """Compare actual spend in one month with the month before, in INR.

    Args:
        month: The later month, as YYYY-MM.
        city: City name. Leave empty for all cities.
        building: Building code. Leave empty for all.
        category: cooling, cleaning, security or repairs. Leave empty for all.
    """
    costs = load("costs")
    months = sorted(costs["month"].unique())
    month = match_value("month", month, months)
    if month == months[0]:
        raise FilterError(f"{month} is the first month in the data, so there is no month before it.")
    previous = months[months.index(month) - 1]
    filters = {"city": city, "building": building, "category": category}
    now, used = apply_filters(costs, {**filters, "month": month})
    before, _ = apply_filters(costs, {**filters, "month": previous})
    spend_now, spend_before = float(now["actual_inr"].sum()), float(before["actual_inr"].sum())
    left_out = {name: rows_left_out("costs", {**used, "month": name}) for name in (previous, month)}
    gaps = sum(part["count"] for part in left_out.values())
    warning = (f"{gaps} cost row(s) were left out across these two months, so part or all of this change "
               "may be missing data and not real spending.") if gaps else ""
    return {"filters": used, "previous_month": previous, "warning": warning,
            "actual_inr": round(spend_now, 2), "previous_actual_inr": round(spend_before, 2),
            "change_inr": round(spend_now - spend_before, 2),
            "change_pct": percent(spend_now - spend_before, spend_before),
            "rows_left_out": left_out,
            "source_rows": source_rows(pd.concat([before, now]))}


@returns_errors
def vendor_late_rate(vendor: str = "", city: str = "", building: str = "", month: str = "",
                     group_by: str = "vendor") -> dict:
    """Show how often vendors finished work orders after the due date.

    Args:
        vendor: Vendor name. Leave empty for all vendors.
        city: City name. Leave empty for all cities.
        building: Building code. Leave empty for all.
        month: Month the job was opened, as YYYY-MM. Leave empty for all months.
        group_by: Breakdown, one or more of vendor, city, building, month, separated by commas.
    """
    jobs, used = apply_filters(load("work_orders"), {"vendor": vendor, "city": city,
                                                     "building": building, "month": month})
    groups = [{**names, **late_summary(part)} for names, part in
              split_groups(jobs, group_by, ["vendor", "city", "building", "month"])]
    return {"filters": used, "total": late_summary(jobs),
            "groups": sorted(groups, key=lambda group: -group["late_rate_pct"]),
            "rows_left_out": rows_left_out("work_orders", used), "source_rows": source_rows(jobs)}


@returns_errors
def work_order_counts(city: str = "", building: str = "", month: str = "", category: str = "",
                      vendor: str = "", group_by: str = "") -> dict:
    """Count work orders, with the average days taken to finish them.

    Args:
        city: City name. Leave empty for all cities.
        building: Building code. Leave empty for all.
        month: Month the job was opened, as YYYY-MM. Leave empty for all months.
        category: Trade: cooling, plumbing or electrical. Leave empty for all.
        vendor: Vendor name. Leave empty for all.
        group_by: Optional breakdown, one or more of city, building, month, category, vendor,
            separated by commas.
    """
    jobs, used = apply_filters(load("work_orders"), {"city": city, "building": building,
                                                     "month": month, "category": category,
                                                     "vendor": vendor})
    groups = [{**names, "work_orders": len(part)} for names, part in
              split_groups(jobs, group_by, ["city", "building", "month", "category", "vendor"])]
    return {"filters": used, "work_orders": len(jobs),
            "average_days_taken": round(float(jobs["days_taken"].mean()), 1), "groups": groups,
            "rows_left_out": rows_left_out("work_orders", used), "source_rows": source_rows(jobs)}


@returns_errors
def city_comparison(month: str = "") -> dict:
    """Compare all cities on spend against budget, work orders and late jobs.

    Args:
        month: Month as YYYY-MM. Leave empty for all months.
    """
    costs, used = apply_filters(load("costs"), {"month": month})
    jobs, _ = apply_filters(load("work_orders"), {"month": month})
    cities = [{"city": city, **spend_summary(part), **late_summary(jobs[jobs["city"] == city])}
              for city, part in costs.groupby("city")]
    return {"filters": used, "cities": cities,
            "rows_left_out": {table: rows_left_out(table, used) for table in ("costs", "work_orders")},
            "source_rows": source_rows(costs) + source_rows(jobs)}


@returns_errors
def data_issues(city: str = "", month: str = "", error: str = "", review_status: str = "") -> dict:
    """List bad rows found in the city files, with the reason and whether a person reviewed them.

    Args:
        city: City name. Leave empty for all cities.
        month: Month as YYYY-MM. Leave empty for all months.
        error: Issue type, such as missing_value or duplicate_row. Leave empty for all.
        review_status: reviewed or unreviewed. Leave empty for both.
    """
    issues = load("issues")
    choices = {"city": sorted(load("costs")["city"].unique()),
               "month": sorted(load("costs")["month"].unique()),
               "error": sorted(issues["error"].unique()),
               "review_status": ["reviewed", "unreviewed"]}
    used = {name: match_value(name, value, choices[name]) for name, value in
            {"city": city, "month": month, "error": error, "review_status": review_status}.items()
            if value}
    for name, value in used.items():
        # An issue with no month could belong to any month, so it always stays in
        issues = issues[issues[name].isin([value, ""] if name == "month" else [value])]
    columns = ["city", "month", "table", "error", "column", "value", "reason", "action", "review_status",
               "source_file", "source_row"]
    return {"filters": used, "count": len(issues),
            "unreviewed": int((issues["review_status"] == "unreviewed").sum()),
            "by_type": {name: int(count) for name, count in issues["error"].value_counts().items()},
            "issues": issues[columns].to_dict("records"), "source_rows": source_rows(issues)}


FUNCTIONS = {function.__name__: function for function in
             (available_filters, budget_vs_actual, month_over_month_change, vendor_late_rate,
              work_order_counts, city_comparison, data_issues)}


def main() -> None:
    """Print one example of each function."""
    last_month = available_filters()["months"][-1]
    examples = {"available_filters": {}, "budget_vs_actual": {"month": last_month, "group_by": "city"},
                "month_over_month_change": {"month": last_month},
                "vendor_late_rate": {"month": last_month}, "work_order_counts": {"month": last_month},
                "city_comparison": {"month": last_month}, "data_issues": {"month": last_month}}
    for name, arguments in examples.items():
        result = FUNCTIONS[name](**arguments)
        hidden = {"source_rows", "rows_left_out", "issues"}
        print(f"\n{name}({arguments})")
        print(json.dumps({key: value for key, value in result.items() if key not in hidden}, indent=1))


if __name__ == "__main__":
    main()

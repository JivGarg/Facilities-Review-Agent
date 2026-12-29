"""Measure how well consolidate.py works by comparing its output with the answer key.

Usage: python check_pipeline.py
Checks the current data, then 3 new seeds in temporary folders. The new seeds include Tokyo
with the correct mapping, which proves a new city needs only a mapping and no new code.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from consolidate import DATA_DIR, MAPPINGS_DIR, PROJECT, consolidate

NEW_SEEDS = [101, 202, 303]


def load_outputs(data_dir: Path) -> dict:
    """Read the answer key and the three files made by consolidate.py."""
    return {"key": json.loads((data_dir / "answer_key.json").read_text(encoding="utf-8")),
            "costs": pd.read_csv(data_dir / "clean" / "costs.csv"),
            "work_orders": pd.read_csv(data_dir / "clean" / "work_orders.csv"),
            "issues": pd.read_csv(data_dir / "issues.csv", keep_default_na=False)}


def compare_errors(outputs: dict, cities: list[str]) -> dict:
    """Count planted errors caught and missed, and rows flagged for no reason."""
    folders = {city.lower() for city in cities}
    planted = {(error["file"], error["line"], error["error"])
               for error in outputs["key"]["planted_errors"]
               if error["file"].split("/")[1] in folders}
    issues = outputs["issues"]
    found = set(zip(issues["source_file"], issues["source_row"], issues["error"]))
    return {"planted": len(planted), "caught": len(planted & found),
            "missed": len(planted - found), "false_alarms": len(found - planted)}


def actual_totals(outputs: dict, city: str, month: str) -> dict:
    """Add up the cleaned data for one city and month, in the same shape as the answer key."""
    costs, jobs = outputs["costs"], outputs["work_orders"]
    costs = costs[(costs["city"] == city) & (costs["month"] == month)]
    jobs = jobs[(jobs["city"] == city) & (jobs["month"] == month)]
    totals = {column: costs[column].sum()
              for column in ("budget", "budget_inr", "actual", "actual_inr")}
    return {**totals, "work_orders": len(jobs), "late_work_orders": jobs["late"].sum()}


def compare_totals(outputs: dict, cities: list[str]) -> dict:
    """Count how many city-month totals match the answer key, to the nearest 0.01."""
    matching = checked = 0
    for city in cities:
        for month, expected in outputs["key"]["correct_totals"][city].items():
            actual = actual_totals(outputs, city, month)
            checked += len(expected)
            matching += sum(abs(actual[name] - value) < 0.01 for name, value in expected.items())
    return {"totals_checked": checked, "totals_matching": matching}


def check(data_dir: Path, mappings_dir: Path) -> dict:
    """Run the cleaning on one folder and score it."""
    summary = consolidate(data_dir, mappings_dir)
    outputs = load_outputs(data_dir)
    return {"seed": outputs["key"]["seed"], "cities": len(summary["cities"]),
            **compare_errors(outputs, summary["cities"]),
            **compare_totals(outputs, summary["cities"])}


def check_new_seed(seed: int) -> dict:
    """Make fresh files in a temporary folder, add the correct Tokyo mapping, and score them."""
    with tempfile.TemporaryDirectory() as folder:
        data_dir, mappings_dir = Path(folder) / "data", Path(folder) / "mappings"
        subprocess.run([sys.executable, str(PROJECT / "generate_raw_inputs.py"),
                        "--seed", str(seed), "--out", str(data_dir)], check=True, capture_output=True)
        shutil.copytree(MAPPINGS_DIR, mappings_dir)
        key = json.loads((data_dir / "answer_key.json").read_text(encoding="utf-8"))
        (mappings_dir / "tokyo.json").write_text(
            json.dumps(key["tokyo_mapping"], ensure_ascii=False), encoding="utf-8")
        return check(data_dir, mappings_dir)


def main() -> None:
    """Score the current data and the new seeds, then print one table."""
    results = [check(DATA_DIR, MAPPINGS_DIR)]
    with ThreadPoolExecutor() as pool:
        results += pool.map(check_new_seed, NEW_SEEDS)
    print(pd.DataFrame(results).to_string(index=False))

    passed = all(row["missed"] == row["false_alarms"] == 0
                 and row["totals_checked"] == row["totals_matching"] for row in results)
    print("\nRESULT:", "PASS" if passed else "FAIL")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()

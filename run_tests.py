"""Ask the agent every question in tests/questions.csv and score the answers with code.

Usage: python run_tests.py [--ids 1,2,3] [--pause 5]
Each run is saved in data/runs/ with a timestamp, so runs can be compared.
"""

import argparse
import re
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

import agent
from llm import get_model

PROJECT = Path(__file__).parent
QUESTIONS_PATH = PROJECT / "tests" / "questions.csv"
RUNS_DIR = PROJECT / "data" / "runs"


# ---------- 1. Scoring ----------

def clean_answer(answer: str) -> str:
    """Drop the sources, months and formatting, so row numbers cannot count as a right answer."""
    text = answer.replace("\u2019", "'").replace("*", "").split("Sources:")[0]
    return re.sub(r"\d{4}-\d{2}(-\d{2})?", " ", text).lower()


def numbers_in(text: str) -> list[float]:
    """Return every number in the text, ignoring signs and commas."""
    return [float(number.replace(",", "")) for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]


def item_found(item: str, text: str) -> bool:
    """Check one expected item. Alternatives are separated by a | sign."""
    for option in item.split("|"):
        option = option.strip().lower()
        if re.fullmatch(r"\d+(\.\d+)?", option):
            allowed = 1 if float(option) >= 1000 else 0.05  # Allow rounding to a whole rupee
            if any(abs(number - float(option)) <= allowed for number in numbers_in(text)):
                return True
        elif option in text:
            return True
    return False


def score(question: dict, result: dict) -> dict:
    """Compare one answer with what was expected."""
    if result["error"]:
        return {"result": "ERROR", "problem": result["error"]}
    text = clean_answer(result["answer"])
    used = {call["function"] for call in result["functions"]}
    problems = [f"missing '{item}'" for item in question["expected"].split(";")
                if item and not item_found(item, text)]
    problems += [f"did not use {name}" for name in question["functions"].split(";")
                 if name and not used & set(name.split("|"))]
    problems += [f"said '{item}'" for item in question["forbidden"].split(";")
                 if item and item.lower() in text]
    return {"result": "FAIL" if problems else "PASS", "problem": ", ".join(problems)}


# ---------- 2. Running ----------

def previous_run() -> str:
    """Describe the last complete run, so the new one can be compared with it."""
    runs = sorted(RUNS_DIR.glob("tests_*.csv"))
    if not runs:
        return "No earlier run to compare with."
    old = pd.read_csv(runs[-1])
    return f"Previous run ({runs[-1].stem}): {(old['result'] == 'PASS').sum()} of {len(old)} passed."


def run_question(question: dict) -> dict:
    """Ask one question and return everything worth saving."""
    started = time.time()
    result = agent.ask(question["question"])
    calls = "; ".join(f"{call['function']}({call['arguments']})" for call in result["functions"])
    return {"id": question["id"], "type": question["type"], "question": question["question"],
            **score(question, result), "seconds": round(time.time() - started, 1),
            "functions_used": calls, "answer": result["answer"]}


def main() -> None:
    """Run the questions one at a time, then print and save the results."""
    parser = argparse.ArgumentParser(description="Test the agent.")
    parser.add_argument("--ids", default="", help="only these question ids, separated by commas")
    parser.add_argument("--pause", type=float, default=5, help="seconds between questions")
    options = parser.parse_args()

    questions = pd.read_csv(QUESTIONS_PATH, dtype=str, keep_default_na=False)
    if options.ids:
        questions = questions[questions["id"].isin(options.ids.split(","))]
    comparison, rows = previous_run(), []
    for question in questions.to_dict("records"):
        if rows:
            time.sleep(options.pause)  # Stay under the requests-per-minute limit
        rows.append(run_question(question))
        print(f"{rows[-1]['id']:>3} {rows[-1]['result']:5} {rows[-1]['question'][:70]}  {rows[-1]['problem']}",
              flush=True)

    results = pd.DataFrame(rows)
    results.insert(0, "model", get_model())
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    # A partial run gets another name, so it is never compared with a full one
    kind = "partial" if options.ids else "tests"
    path = RUNS_DIR / f"{kind}_{datetime.now():%Y-%m-%d_%H%M%S}.csv"
    results.to_csv(path, index=False, encoding="utf-8-sig")

    print("\n" + pd.crosstab(results["type"], results["result"]).to_string())
    passed, errors = (results["result"] == "PASS").sum(), (results["result"] == "ERROR").sum()
    print(f"\nPassed {passed} of {len(results)} ({passed / len(results):.0%}). "
          f"Not answered because of Gemini errors: {errors}.")
    print(comparison)
    print(f"Saved {path.relative_to(PROJECT)}")


if __name__ == "__main__":
    main()

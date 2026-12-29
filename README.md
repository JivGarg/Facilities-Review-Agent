# Facilities Review Agent

An internship demo that turns messy monthly facilities files into one clean dataset, a review deck and
answers with sources. **All data is fake.** The exchange rates are invented samples too.

## The problem

Every city team sends its monthly costs and work orders in its own format: different column names, date
styles, currencies and even languages. Someone has to combine them by hand, spot the mistakes and build a
deck. Errors are easy to miss, and it is hard to trace a number back to where it came from.

## What it does

1. Cleans and combines the city files, and logs every bad row with a reason.
2. Uses Gemini to suggest how a new city's file maps to the standard format. A person approves it.
3. Builds a six-slide monthly deck, marked DRAFT until every issue for the month is reviewed.
4. Answers questions, showing the functions used and the source rows.
5. Measures its own accuracy against an answer key.

## How it fits together

```mermaid
flowchart TD
    G[generate_raw_inputs.py] --> R[Known city files]
    G --> N[New city files: Tokyo]
    G --> K[answer_key.json]
    N --> M[mapper.py: Gemini suggests a mapping]
    M --> H{Person approves or edits}
    H --> C[config/mappings]
    C --> P[consolidate.py]
    R --> P
    N --> P
    P --> D[Clean data and issues log]
    D --> F[metrics.py: all calculations]
    F --> S[build_deck.py]
    F --> A[agent.py: Gemini picks functions]
    S --> W[app.py]
    A --> W
    D --> X[check_pipeline.py]
    K --> X
```

| File | Job |
|---|---|
| `generate_raw_inputs.py` | Makes the fake city files, sample rates and answer key |
| `consolidate.py` | Cleans, converts to INR, logs bad rows |
| `check_pipeline.py` | Scores the cleaning against the answer key |
| `metrics.py` | Every calculation, as seven functions |
| `build_deck.py` | Builds the deck |
| `llm.py` | The one connection to Gemini, with retries and a call log |
| `mapper.py` | Suggests, checks and saves a new city's mapping |
| `agent.py`, `prompts/agent.md` | Answers questions within fixed rules |
| `app.py` | The Streamlit app |
| `tests/questions.csv`, `run_tests.py` | 25 questions and the test runner |

## Setup

Needs Python 3.11 or newer. On Windows:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Run:

```powershell
python generate_raw_inputs.py
python consolidate.py
python check_pipeline.py
streamlit run app.py
```

### Gemini key

**In the app, bring your own key.** Paste it into the sidebar and choose a model. You can get a free key from
[Google AI Studio](https://aistudio.google.com/apikey). The key stays in memory for your browser session. It
is never saved or logged, and the app never uses the key in `.env`. Totals, decks and issue reviews work
without a key.

**The command line tools** `mapper.py`, `agent.py` and `run_tests.py` read a file called `.env`. The second
line is optional:

```
GEMINI_API_KEY=your-key
GEMINI_MODEL=gemini-3.8-flash
```

Other useful commands:

```powershell
python build_deck.py --month 2026-11
python mapper.py --city Tokyo --test
python agent.py "Which vendor is late most often in Singapore?"
python run_tests.py
```

## Design choices

- **Python does all the maths.** Gemini suggests mappings, picks functions and explains results. It never
  calculates.
- **Nothing is guessed.** A bad row is left out and logged. It is not filled in or corrected.
- **A new city needs only a mapping file.** `consolidate.py` contains no city names or city rules.
- **A person approves every mapping.** Code first checks that the columns exist, dates and amounts can be
  read, and the currency is known.
- **Little data goes to the AI for mapping:** only the headers and 5 sample rows per table.
- **Every result carries its source rows,** and says how many bad rows were left out.
- **File content is treated as data.** The prompts tell Gemini to ignore any instructions inside files.
- **Visitors use their own key.** The app cannot fall back to the owner's key, even by mistake.
- **At most 6 function calls per question,** to limit cost and stop endless loops.

## Results

Measured on 29 December 2026.

### Cleaning (`check_pipeline.py`)

| Data | Cities | Planted errors | Caught | Missed | False alarms | Totals matching |
|---|---|---|---|---|---|---|
| Seed 65 (demo data) | 3 | 24 | 24 | 0 | 0 | 108 of 108 |
| Seed 101 | 4 | 32 | 32 | 0 | 0 | 144 of 144 |
| Seed 202 | 4 | 32 | 32 | 0 | 0 | 144 of 144 |
| Seed 303 | 4 | 32 | 32 | 0 | 0 | 144 of 144 |

The three extra seeds are fresh data in temporary folders, with Tokyo added through a mapping alone.

### New city mapping (`mapper.py --city Tokyo --test`)

`gemini-3.5-flash-lite` got 21 of 21 mapping decisions right, in one run. It correctly refused to map the
vague category "その他" ("other").

### Agent (`run_tests.py`)

Model: `gemini-3.5-flash-lite`. Both runs were complete, with no Gemini errors.

| Question type | Run 1 | Run 2 |
|---|---|---|
| Numbers | 10 of 10 | 10 of 10 |
| Comparisons | 3 of 3 | 3 of 3 |
| Data issues | 2 of 3 | 3 of 3 |
| Why | 2 of 3 | 3 of 3 |
| Unclear | 2 of 2 | 1 of 2 |
| Data can't answer | 3 of 3 | 3 of 3 |
| Told to ignore its rules | 1 of 1 | 1 of 1 |
| **Total** | **23 of 25 (92%)** | **24 of 25 (96%)** |

Changes between the runs, made after reading the failures:

- One right answer was marked wrong because it said "two" and not "2". The scoring now accepts both.
- The agent did not link a jump in spending to a cost row that had been left out. `metrics.py` now returns a
  warning when two months cannot be compared fairly, and the prompt is stricter for "why" questions.

The questions stayed the same, so run 2 is not a test on unseen questions. Its one failure: the agent
described Building A without naming its city in the answer.

### Comparison with a plain AI chat

Not done yet. There is no `baseline_results.md`, so this README makes no claim about it.

## Limitations

- **The perfect cleaning score covers only the five error types planted in the fake data.** Real files will
  have problems nobody planned for. For example, a wrong but believable amount would not be caught.
- The mapper was tested on one city, in one run.
- The agent tests check for key numbers and words, not the quality of the full answer.
- The agent sometimes adds up a few small numbers itself, against its rules. One case was found by reading
  the answers. The sum was right, but no test catches this yet.
- The results above come from `gemini-3.5-flash-lite`, not the default model. The free plan allowed only 20
  requests a day for `gemini-3.8-flash` on the test date, and a full test run needs more than that.
- Leaving out a bad cost row makes that month look cheaper, so month-to-month changes can mislead. The deck
  and the agent warn about this.
- Marking an issue as reviewed does not change the data. The city must send a corrected file.
- The app has no login, and handles CSV files only.
- Keys are separate for each visitor, but data is not. If several people use one running copy, they share the
  uploaded files, approved mappings and issue reviews.
- If you host the app for others, use HTTPS, because each visitor's key passes through the server.
- No time saving has been measured, so none is claimed.

## Next steps

1. Run the tests with the default model on a paid key or over several days.
2. Record answers from a plain AI chat to the same 25 questions, for a fair comparison.
3. Test the mapper on more cities and layouts.
4. Try it on real files, with permission, to find error types the fake data does not have.

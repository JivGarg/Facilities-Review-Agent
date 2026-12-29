"""The demo app. Start it with: streamlit run app.py"""

import re

import pandas as pd
import streamlit as st

import agent
import mapper
import metrics
from build_deck import build_deck
from consolidate import DATA_DIR, MAPPINGS_DIR, REQUIRED, consolidate, load_rates
from llm import MODELS, LLMError, get_model

ISSUES_PATH = DATA_DIR / "issues.csv"
KEY_PAGE = "https://aistudio.google.com/apikey"
NO_KEY = ("This feature uses AI, so it needs your Gemini API key. Paste it into the sidebar on the left.\n\n"
          "**Needs a key:** the chatbot, AI mapping for a new city, and draft messages.\n\n"
          "**Works without a key:** processing files, totals, building decks, and reviewing data issues.")
FILE_NAME = r"\d{4}-\d{2}_(costs|work_orders)\.csv"


def ai_settings() -> None:
    """Ask for the visitor's own Gemini key and a model. Both last only for this browser session."""
    st.sidebar.header("AI settings")
    st.sidebar.text_input("Your Gemini API key", type="password", key="api_key")
    st.sidebar.caption("Kept in memory for this session only, never saved or logged. Refreshing the page "
                       f"clears it. [Get a free key]({KEY_PAGE})")
    default = get_model()
    options = [default, *(name for name in MODELS if name != default)]
    st.sidebar.selectbox("AI model", options, key="model",
                         format_func=lambda name: f"{name} ({MODELS.get(name, 'set in .env')})")
    st.sidebar.caption("Used by Ask, Add City and draft messages. Totals and decks do not use AI.")


def ai_choice() -> dict:
    """Return the visitor's model and key. The key is always passed, so .env is never used here."""
    return {"model": st.session_state["model"], "api_key": st.session_state["api_key"].strip()}


# ---------- 1. Run Review ----------

def show_totals(month: str) -> None:
    """Show the main numbers and the city table for one month."""
    spend = metrics.budget_vs_actual(month=month)["total"]
    late = metrics.vendor_late_rate(month=month)["total"]
    issues = metrics.data_issues(month=month)
    boxes = st.columns(4)
    boxes[0].metric("Budget (INR)", f"{spend['budget_inr']:,.0f}")
    boxes[1].metric("Actual (INR)", f"{spend['actual_inr']:,.0f}", f"{spend['variance_pct']:+.1f}% vs budget",
                    delta_color="inverse")
    boxes[2].metric("Late work orders", f"{late['late']} of {late['work_orders']}")
    boxes[3].metric("Issues not reviewed", f"{issues['unreviewed']} of {issues['count']}")
    st.dataframe(pd.DataFrame(metrics.city_comparison(month)["cities"]), hide_index=True)


def review_tab() -> None:
    """Process the files, show totals and offer the deck."""
    if st.button("Process files", type="primary"):
        summary = consolidate()
        st.success(f"Cleaned {summary['costs']} cost rows and {summary['work_orders']} work orders from "
                   f"{', '.join(summary['cities'])}. Logged {summary['issues']} issues.")
        if summary["cities_without_mapping"]:
            waiting = ", ".join(name.title() for name in summary["cities_without_mapping"])
            st.info(f"No approved mapping yet for {waiting}. Use the Add City tab.")
    filters = metrics.available_filters()
    if "error" in filters:
        st.info("Click Process files to start.")
        return
    month = st.selectbox("Month", filters["months"][::-1], key="review_month")
    show_totals(month)
    if st.button("Build deck"):
        path = build_deck(month)
        if path.stem.endswith("DRAFT"):
            st.warning("This deck is marked DRAFT because some issues for the month are not reviewed.")
        st.download_button("Download deck", path.read_bytes(), file_name=path.name)


# ---------- 2. Data Issues ----------

def save_reviews(edited: pd.DataFrame) -> None:
    """Save which issues a person has reviewed."""
    issues = pd.read_csv(ISSUES_PATH, dtype=str, keep_default_na=False)
    status = {row.issue_id: "reviewed" if row.reviewed else "unreviewed" for row in edited.itertuples()}
    issues["review_status"] = issues["issue_id"].map(status).fillna(issues["review_status"])
    issues.to_csv(ISSUES_PATH, index=False, encoding="utf-8-sig")


def draft_request(city: str, month: str) -> None:
    """Ask the agent to draft a message about the open issues. Nothing is sent."""
    question = (f"Draft a message to the {city} team asking them to correct the unreviewed data issues "
                f"for {'all months' if month == 'All' else month}.")
    with st.spinner("Writing the draft..."):
        result = agent.ask(question, **ai_choice())
    if result["error"]:
        st.error(result["error"])
    else:
        st.text_area("Draft message. Copy it to send it yourself.", result["answer"], height=320)


def issues_tab() -> None:
    """List issues, let a person mark them reviewed, and draft a request."""
    if "error" in metrics.available_filters():
        st.info("Process the files first, in the Run Review tab.")
        return
    issues = pd.read_csv(ISSUES_PATH, dtype=str, keep_default_na=False)
    if issues.empty:
        st.success("No data issues found.")
        return
    left, right = st.columns(2)
    city = left.selectbox("City", ["All", *sorted(issues["city"].unique())])
    month = right.selectbox("Month", ["All", *sorted(issues["month"].unique(), reverse=True)], key="issue_month")
    shown = issues[(issues["city"].eq(city) | (city == "All")) & (issues["month"].eq(month) | (month == "All"))]
    table = shown[["issue_id", "error", "reason", "action", "row_text"]].copy()
    table.insert(0, "reviewed", shown["review_status"] == "reviewed")
    edited = st.data_editor(table, hide_index=True, disabled=[name for name in table if name != "reviewed"],
                            key=f"issues_{city}_{month}")
    if st.button("Save reviews"):
        save_reviews(edited)
        st.success("Saved. Reviewed rows still stay out of the totals until the city sends a corrected file.")
    if city == "All":
        st.caption("Choose a city to draft a request to its team.")
    elif not ai_choice()["api_key"]:
        st.info(NO_KEY)
    elif st.button(f"Draft a request to the {city} team"):
        draft_request(city, month)


# ---------- 3. Add City ----------

def save_uploads(city: str, uploads: list) -> None:
    """Save uploaded files in the new city's folder, if their names are in the expected form."""
    folder = mapper.city_folder(city)
    wrong = [upload.name for upload in uploads if not re.fullmatch(FILE_NAME, upload.name)]
    if wrong:
        st.error(f"Rename {', '.join(wrong)} to look like 2026-11_costs.csv or 2026-11_work_orders.csv.")
        return
    folder.mkdir(parents=True, exist_ok=True)
    for upload in uploads:
        (folder / upload.name).write_bytes(upload.getvalue())
    st.success(f"Saved {len(uploads)} files for {city}.")


def edit_mapping(mapping: dict, tables: dict) -> dict:
    """Show the suggestion as editable fields and return the edited mapping."""
    boxes = st.columns(3)
    currencies = list(load_rates())
    chosen = currencies.index(mapping["currency"]) if mapping["currency"] in currencies else None
    edited = {"city": mapping["city"], "currency": boxes[0].selectbox("Currency", currencies, index=chosen),
              "date_format": boxes[1].text_input("Date format", mapping["date_format"]),
              "month_format": boxes[2].text_input("Month format", mapping["month_format"]),
              "columns": {}, "categories": {}}
    for table, box in zip(REQUIRED, st.columns(2)):
        headers = list(tables[table].columns)
        box.markdown(f"**Columns in {table.replace('_', ' ')}**")
        edited["columns"][table] = {
            field: box.selectbox(field, headers, key=f"{table}_{field}", placeholder="Choose a column",
                                 index=headers.index(header) if header in headers else None) or ""
            for field, header in mapping["columns"][table].items()}
    st.markdown("**Categories.** Add a row for any name that is missing.")
    standard = sorted(set(sum(mapper.CATEGORIES.values(), [])))
    rows = pd.DataFrame(list(mapping["categories"].items()), columns=["city_name", "standard_name"])
    rows = st.data_editor(rows, num_rows="dynamic", hide_index=True, column_config={
        "standard_name": st.column_config.SelectboxColumn(options=standard)})
    edited["categories"] = {row.city_name.strip(): row.standard_name for row in rows.dropna().itertuples()}
    return edited


def approve_mapping(mapping: dict, tables: dict) -> None:
    """Check the mapping, then let a named person approve it."""
    checks = mapper.validate_mapping(mapping, tables)
    for problem in checks["errors"]:
        st.error(problem)
    for warning in checks["warnings"]:
        st.warning(warning)
    name = st.text_input("Your name, to approve this mapping")
    if st.button("Approve and process", type="primary", disabled=bool(checks["errors"]) or not name.strip()):
        mapper.save_mapping(mapping, tables, name)
        summary = consolidate()
        st.session_state.pop("suggestion")
        st.success(f"Saved. {mapping['city']} is now included, with {summary['issues']} issues logged in total.")


def add_city_tab() -> None:
    """Upload a new city's files, get a suggested mapping, edit it and approve it."""
    city = st.text_input("City name", "Tokyo").strip()
    try:
        folder = mapper.city_folder(city)
    except ValueError as problem:
        st.error(str(problem))
        return
    if (DATA_DIR / "raw" / city.lower()).exists():
        st.info(f"{city} is already set up.")
        return
    if (MAPPINGS_DIR / f"{city.lower()}.json").exists():
        st.info(f"{city} already has an approved mapping. Approving a new one will replace it.")
    uploads = st.file_uploader("Files named like 2026-11_costs.csv and 2026-11_work_orders.csv",
                               type="csv", accept_multiple_files=True)
    if uploads and st.button("Save uploaded files"):
        save_uploads(city, uploads)
    st.caption(f"{len(list(folder.glob('*.csv')))} files are ready for {city}.")

    if not ai_choice()["api_key"]:
        st.info(NO_KEY)
    elif st.button("Suggest a mapping with AI"):
        try:
            with st.spinner("Gemini is reading the headers and 5 sample rows of each table..."):
                st.session_state["suggestion"] = {"city": city, **mapper.suggest_mapping(city, **ai_choice())}
        except (ValueError, LLMError) as problem:
            st.error(str(problem))
    suggestion = st.session_state.get("suggestion")
    if not suggestion or suggestion["city"] != city:
        return
    st.subheader("AI suggestion")
    st.dataframe(pd.DataFrame(suggestion["confidence"]), hide_index=True)
    for question in suggestion["questions"]:
        st.info(f"Question from the AI: {question}")
    st.subheader("Edit and approve")
    tables = mapper.read_city(city)
    approve_mapping(edit_mapping(suggestion["mapping"], tables), tables)


# ---------- 4. Ask ----------

def show_message(message: dict) -> None:
    """Show one chat message, with the functions and source rows behind it."""
    with st.chat_message("user" if message["role"] == "user" else "assistant"):
        st.markdown(message["text"])
        if message.get("functions"):
            with st.expander("Functions used and source rows"):
                for call in message["functions"]:
                    st.code(f"{call['function']}({call['arguments']})")
                rows = [{"file": source["file"], "rows": ", ".join(map(str, source["rows"]))}
                        for source in message["source_rows"]]
                st.dataframe(pd.DataFrame(rows), hide_index=True)


def ask_tab() -> None:
    """Chat with the agent."""
    messages = st.session_state.setdefault("messages", [])
    for message in messages:
        show_message(message)
    has_key = bool(ai_choice()["api_key"])
    if not has_key:
        st.info(NO_KEY)
    question = st.chat_input("Ask about budgets, work orders, vendors or data issues", disabled=not has_key)
    if not question:
        return
    show_message({"role": "user", "text": question})
    with st.spinner("Checking the data..."):
        result = agent.ask(question, [{"role": m["role"], "text": m["text"]} for m in messages],
                           **ai_choice())
    if result["error"]:
        st.error(result["error"])
        return
    reply = {"role": "model", "text": result["answer"], "functions": result["functions"],
             "source_rows": result["source_rows"]}
    show_message(reply)
    messages += [{"role": "user", "text": question}, reply]


def main() -> None:
    """Lay out the page."""
    st.set_page_config(page_title="Facilities Review Agent", layout="wide")
    st.title("Facilities Review Agent")
    st.caption("Sample data for a demo. No figure here is real.")
    ai_settings()
    names = ["Run Review", "Data Issues", "Add City", "Ask"]
    for tab, show in zip(st.tabs(names), (review_tab, issues_tab, add_city_tab, ask_tab)):
        with tab:
            show()


main()

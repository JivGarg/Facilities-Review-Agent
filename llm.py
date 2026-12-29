"""The one shared connection to Gemini, with retries, clear errors and a log of every call.

Command line tools use the key in .env. The app always passes in the visitor's own key instead.

Usage: python llm.py    (makes one tiny call to test the key in .env)
"""

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

import httpx2
from dotenv import dotenv_values
from google import genai
from google.genai import errors, types

PROJECT = Path(__file__).parent
LOG_PATH = PROJECT / "data" / "runs" / "llm_calls.jsonl"
DEFAULT_MODEL = "gemini-3.8-flash"
# The models a user can pick in the app, with a note about each
MODELS = {
    "gemini-3.8-flash": "default, 20 free requests a day",
    "gemini-3.5-flash-lite": "used for the test scores",
    "gemini-3.1-flash-lite": "lighter, not scored",
}
RETRY_WAITS = [5, 15, 40]                # Seconds to wait before each new try
MAX_WAIT = 90                            # A longer wait means the daily limit is used up
RETRY_CODES = {429, 500, 502, 503, 504}  # Rate limit reached, or Google's servers are busy
TIMEOUT_MS = 45_000

MESSAGES = {
    400: "Gemini rejected the request. Check that the API key is correct.",
    401: "Gemini did not accept the API key. Check that it is correct.",
    403: "This API key is not allowed to use the model. Try another model or key.",
    404: "Gemini does not know this model name. Choose another model.",
    429: "The Gemini rate limit is used up. Wait a minute and try again.",
    503: "Gemini is overloaded right now. Try again in a few minutes.",
    504: "Gemini took too long to reply. Try again in a few minutes.",
}


DAILY_LIMIT = ("Today's free Gemini requests for {model} are used up. Choose another "
               "model, try again tomorrow, or use a paid key.")


class LLMError(Exception):
    """A problem with Gemini, explained in plain English."""


def read_setting(name: str) -> str:
    """Read a setting from the environment or .env, without copying .env into the environment."""
    return os.getenv(name) or dotenv_values(PROJECT / ".env").get(name) or ""


def get_model() -> str:
    """Return the model name from GEMINI_MODEL, or the default."""
    return read_setting("GEMINI_MODEL") or DEFAULT_MODEL


def get_client(api_key: str | None = None) -> genai.Client:
    """Create the Gemini client.

    Only None means "use the key in .env". An empty key is an error, so the app can never
    fall back to the owner's key by accident.
    """
    key = (read_setting("GEMINI_API_KEY") if api_key is None else api_key).strip()
    if not key:
        raise LLMError("No Gemini API key. Enter one in the app, or add GEMINI_API_KEY to .env "
                       "for the command line tools.")
    if not re.fullmatch(r"[\w.\-]{20,200}", key, flags=re.ASCII):
        raise LLMError("That does not look like a Gemini API key. Copy it again from Google AI Studio.")
    return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))


def log_call(purpose: str, model: str, started: float, status: str, usage=None) -> None:
    """Add one line to the log. The key and the message text are never logged."""
    entry = {"time": datetime.now().isoformat(timespec="seconds"), "purpose": purpose,
             "model": model, "seconds": round(time.time() - started, 2), "status": status,
             "input_tokens": getattr(usage, "prompt_token_count", None),
             "output_tokens": getattr(usage, "candidates_token_count", None),
             "thinking_tokens": getattr(usage, "thoughts_token_count", None),
             "total_tokens": getattr(usage, "total_token_count", None)}
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")


def wait_asked_for(problem: errors.APIError) -> float:
    """Return how many seconds Google says to wait, or 0 if it does not say."""
    match = re.search(r"'retryDelay': '(\d+(?:\.\d+)?)s'", str(problem.details))
    return float(match.group(1)) if match else 0


def generate(contents, config: types.GenerateContentConfig, purpose: str, model: str = "",
             api_key: str | None = None):
    """Call Gemini, trying again if it is busy or the connection drops. Raise an LLMError if it still fails."""
    client, model = get_client(api_key), model or get_model()
    for wait in [*RETRY_WAITS, None]:
        started = time.time()
        try:
            response = client.models.generate_content(model=model, contents=contents, config=config)
        except errors.APIError as problem:
            log_call(purpose, model, started, f"error {problem.code}")
            asked = wait_asked_for(problem)
            if problem.code == 429 and asked > MAX_WAIT:
                raise LLMError(DAILY_LIMIT.format(model=model))
            if problem.code in RETRY_CODES and wait is not None:
                time.sleep(max(wait, asked))
                continue
            raise LLMError(MESSAGES.get(problem.code, f"Gemini returned error {problem.code}."))
        except (httpx2.HTTPError, OSError) as problem:
            log_call(purpose, model, started, type(problem).__name__)
            if wait is not None:
                time.sleep(wait)
                continue
            raise LLMError("Could not reach Gemini. Check the internet connection.")
        log_call(purpose, model, started, "ok", response.usage_metadata)
        return response


def main() -> None:
    """Make one small call to check the key and model."""
    try:
        response = generate("Reply with the single word: ready", types.GenerateContentConfig(), "test")
        print(f"{get_model()}: {response.text}")
    except LLMError as problem:
        raise SystemExit(f"FAILED: {problem}")


if __name__ == "__main__":
    main()

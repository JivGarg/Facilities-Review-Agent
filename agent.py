"""Answer questions by letting Gemini choose metrics functions. Python does all the maths.

Usage: python agent.py "Why did Building A cooling go over budget in November?"
"""

import sys
from pathlib import Path

from google.genai import types

import llm
from metrics import FUNCTIONS

PROMPT_PATH = Path(__file__).parent / "prompts" / "agent.md"
MAX_CALLS = 6
LIMIT_MESSAGE = "The limit of 6 function calls is used up. Answer with the results you have."


def make_config(allow_functions: bool) -> types.GenerateContentConfig:
    """Set up the rules and functions. We run the functions ourselves, so we can log and limit them."""
    mode = "AUTO" if allow_functions else "NONE"
    return types.GenerateContentConfig(
        system_instruction=PROMPT_PATH.read_text(encoding="utf-8"),
        tools=list(FUNCTIONS.values()),
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode=mode)),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))


def run_function(name: str, arguments: dict) -> dict:
    """Run one metrics function. Problems are returned as text so Gemini can correct itself."""
    if name not in FUNCTIONS:
        return {"error": f"There is no function called {name}."}
    try:
        return FUNCTIONS[name](**arguments)
    except TypeError as problem:
        return {"error": f"Wrong arguments: {problem}"}


def merge_sources(results: list[dict]) -> list[dict]:
    """Combine the source rows of several results, without repeats."""
    files = {}
    for result in results:
        for source in result.get("source_rows", []):
            files.setdefault(source["file"], set()).update(source["rows"])
    return [{"file": file, "rows": sorted(rows)} for file, rows in sorted(files.items())]


def make_contents(question: str, history: list[dict]) -> list[types.Content]:
    """Turn earlier messages and the new question into Gemini's format."""
    messages = [*history, {"role": "user", "text": question}]
    return [types.Content(role=message["role"], parts=[types.Part.from_text(text=message["text"])])
            for message in messages]


def answer_calls(calls: list, used: list[dict], results: list[dict]) -> types.Content:
    """Run the functions Gemini asked for, up to the limit, and package the results."""
    parts = []
    for call in calls:
        arguments = dict(call.args or {})
        if len(used) < MAX_CALLS:
            result = run_function(call.name, arguments)
            used.append({"function": call.name, "arguments": arguments})
            results.append(result)
        else:
            result = {"error": LIMIT_MESSAGE}
        parts.append(types.Part(function_response=types.FunctionResponse(
            id=call.id, name=call.name, response=result)))
    return types.Content(role="user", parts=parts)


def ask(question: str, history: list[dict] | None = None, model: str = "",
        api_key: str | None = None) -> dict:
    """Answer one question. History is a list of {"role": "user" or "model", "text": ...}.

    An empty model means the default from llm.py. No api_key means the key in .env.
    """
    contents = make_contents(question, history or [])
    used, results = [], []
    try:
        while True:
            response = llm.generate(contents, make_config(len(used) < MAX_CALLS), "agent",
                                    model, api_key)
            calls = response.function_calls
            if not calls or len(used) >= MAX_CALLS:
                break
            contents.append(response.candidates[0].content)
            contents.append(answer_calls(calls, used, results))
    except llm.LLMError as problem:
        return {"answer": "", "error": str(problem), "functions": used, "source_rows": []}
    return {"answer": response.text or "Gemini gave no answer. Try asking in another way.",
            "error": None, "functions": used, "source_rows": merge_sources(results)}


def main() -> None:
    """Answer the question given on the command line."""
    if len(sys.argv) < 2:
        raise SystemExit('Usage: python agent.py "your question"')
    sys.stdout.reconfigure(encoding="utf-8")
    result = ask(" ".join(sys.argv[1:]))
    if result["error"]:
        raise SystemExit(f"FAILED: {result['error']}")
    print(result["answer"])
    print("\nFunctions used:")
    for call in result["functions"]:
        print(f"- {call['function']}({call['arguments']})")


if __name__ == "__main__":
    main()

"""
LLM File System Assistant.

The model never touches the disk directly. It decides which tools to call
(read_file, list_files, write_file, search_in_file); this script executes them
and feeds results back until the model answers the user.

Usage:
    python llm_file_assistant.py
    python llm_file_assistant.py --query "Find resumes mentioning Python experience"
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

from fs_tools import TOOL_DEFINITIONS, TOOLS

load_dotenv()

SYSTEM_PROMPT = """You are a file-system assistant for resume screening.

Use the provided tools to inspect files. Do not invent file contents.
Resumes live in the resumes/ folder. If a path fails, call list_files("resumes")
and retry with the correct relative path (for example resumes/resume_john_doe.pdf).
Typical workflow:
1. list_files to discover what is in a folder
2. read_file or search_in_file on each relevant document
3. write_file when the user asks you to save a summary or report
   (put generated summaries under outputs/)

Keep answers concise. Name the files you used. When you write a file,
tell the user the path.
"""

MAX_TOOL_ROUNDS = 12


def _run_tool(name: str, arguments: dict):
    fn = TOOLS.get(name)
    if fn is None:
        return {"success": False, "error": f"Unknown tool: {name}"}
    try:
        return fn(**arguments)
    except TypeError as exc:
        return {"success": False, "error": f"Bad arguments for {name}: {exc}"}


def run_query(client: OpenAI, user_query: str, model: str) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_query},
    ]

    for round_num in range(1, MAX_TOOL_ROUNDS + 1):
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=TOOL_DEFINITIONS,
            tool_choice="auto",
        )
        message = response.choices[0].message
        messages.append(message)

        if not message.tool_calls:
            return (message.content or "").strip()

        print(f"\n--- tool round {round_num} ---")
        for call in message.tool_calls:
            args = json.loads(call.function.arguments or "{}")
            print(f"[tool call] {call.function.name}({json.dumps(args)})")
            result = _run_tool(call.function.name, args)

            preview = json.dumps(result, ensure_ascii=False)
            if len(preview) > 500:
                preview = preview[:500] + "...(truncated)"
            print(f"[tool result] {preview}")

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )

    return "Stopped: too many tool rounds. Try a more specific query."


def main() -> int:
    parser = argparse.ArgumentParser(description="LLM-powered file system assistant")
    parser.add_argument("--query", "-q", help="Single question (skips interactive mode)")
    parser.add_argument(
        "--model",
        default=os.getenv("OPENAI_MODEL")
        or os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        help="Chat model (default: openai/gpt-4o-mini via OpenRouter)",
    )
    args = parser.parse_args()

    api_key = os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        print(
            "Missing OPENROUTER_API_KEY (or OPENAI_API_KEY).\n"
            "Copy .env.example to .env and add your key, then retry.\n"
            "You can still demo Part A with:  python fs_tools.py",
            file=sys.stderr,
        )
        return 1

    base_url = os.getenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        default_headers={
            "HTTP-Referer": "http://localhost",
            "X-Title": "LLM File System Assistant",
        },
    )

    if args.query:
        print("User:", args.query)
        answer = run_query(client, args.query, args.model)
        print("\nAssistant:\n", answer)
        return 0

    print("LLM File System Assistant  |  type 'quit' to exit")
    print("Example: Find resumes mentioning Python experience")
    while True:
        try:
            query = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not query:
            continue
        if query.lower() in {"quit", "exit"}:
            return 0
        answer = run_query(client, query, args.model)
        print("\nAssistant:\n", answer)


if __name__ == "__main__":
    raise SystemExit(main())

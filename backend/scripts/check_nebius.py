"""Check that Nebius Token Factory works for the Ask tab, before a demo.

    set NEBIUS_API_KEY in your shell first (never commit it), then:
    python scripts/check_nebius.py                 # list models, probe the default model
    python scripts/check_nebius.py MODEL_ID ...    # probe specific models

For each model it sends one small request with the search_entities tool and
reports whether the model answered with a proper tool call. The Ask tab needs that.
Each probe is one short request (a few hundred tokens).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import openai

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from playgraph.ask import NEBIUS_BASE_URL, NEBIUS_DEFAULT_MODEL, openai_tools  # noqa: E402


def main(argv: list[str]) -> int:
    key = os.environ.get("NEBIUS_API_KEY")
    if not key:
        print("NEBIUS_API_KEY is not set in this shell.")
        return 2
    client = openai.OpenAI(base_url=NEBIUS_BASE_URL, api_key=key)

    try:
        models = sorted(m.id for m in client.models.list())
    except openai.AuthenticationError:
        print("Nebius rejected the key (401). Check NEBIUS_API_KEY.")
        return 1
    print(f"{len(models)} models available to this key. Chat-sized candidates:")
    for m in models:
        if any(k in m.lower() for k in ("qwen3", "llama-3.3", "llama-4", "deepseek", "gpt-oss", "kimi", "glm")):
            print("  ", m)

    targets = argv or [os.environ.get("NEBIUS_MODEL", NEBIUS_DEFAULT_MODEL)]
    tools = [t for t in openai_tools() if t["function"]["name"] == "search_entities"]
    print()
    ok_any = False
    for model in targets:
        if model not in models:
            print(f"[missing] {model}: not in this account's model list")
            continue
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": "Use the tools to look things up. Do not answer from memory."},
                    {"role": "user", "content": "Find the player called Mia."},
                ],
                tools=tools, tool_choice="auto", temperature=0, max_tokens=512,
            )
        except openai.APIStatusError as e:
            print(f"[error]   {model}: {e.status_code} {e.message}")
            continue
        calls = resp.choices[0].message.tool_calls or []
        if calls and calls[0].function.name == "search_entities":
            args = json.loads(calls[0].function.arguments or "{}")
            print(f"[ok]      {model}: called search_entities({args})")
            ok_any = True
        else:
            text = (resp.choices[0].message.content or "").strip().replace("\n", " ")[:120]
            print(f"[no tool] {model}: replied with text instead of a tool call: {text!r}")
    if ok_any:
        print("\nUse a model marked [ok]: set NEBIUS_MODEL to it before starting the API.")
    return 0 if ok_any else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

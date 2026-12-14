"""Send one tiny request per provider and print the rate-limit headers it returns (keys never printed).

Run: uv run --env-file .env python scripts/probe_limits.py [groq|gemini][:model] ...
"""

import os
import sys

import httpx

PROVIDERS = {
    "groq": ("GROQ_API_KEY", "https://api.groq.com/openai/v1/chat/completions", "openai/gpt-oss-120b"),
    "gemini": (
        "GEMINI_API_KEYS",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "gemini-3.8-flash",
    ),
}


def probe(arg: str) -> None:
    name, _, override = arg.partition(":")
    var, url, model = PROVIDERS[name]
    model = override or model
    key = os.environ.get(var, "").split(",")[0].strip()
    if not key:
        print(f"{name}: {var} not set")
        return
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with OK."}],
        "max_completion_tokens": 20,
    }
    r = httpx.post(url, json=body, headers={"authorization": f"Bearer {key}"}, timeout=60)
    print(f"{name} {model}: HTTP {r.status_code}")
    for h, v in sorted(r.headers.items()):
        if "ratelimit" in h or h == "retry-after":
            print(f"  {h}: {v}")
    if r.status_code != 200:
        print("  " + r.text[:400].replace(key, "<key>"))
    else:
        u = r.json().get("usage", {})
        print(f"  usage: {u.get('prompt_tokens')} in / {u.get('completion_tokens')} out")


for name in sys.argv[1:] or ["groq"]:
    probe(name)

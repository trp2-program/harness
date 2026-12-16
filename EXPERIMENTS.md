# Experiments

Each experiment: question, setup, result, decision.

| # | Date | Question | Setup | Result | Decision |
|---|---|---|---|---|---|
| E1 | 2026-12-15 | What are Groq's real free limits? | One tiny request per model with `scripts/probe_limits.py`, reading the `x-ratelimit-*` headers | gpt-oss-120b, gpt-oss-20b, qwen3.8-27b: each 100 requests/day and 8,000 tokens/min, counted per model; request allowance refills one every 14m24s (rolling, not midnight); llama-3.3-70b-versatile not available to this account (404) | Read and examine chains use all three Groq models (300 requests/day); pool counts Groq per model on a rolling 24 h window |

## E2: Writing a spec from interviews with free models (16 Dec 2026)

Six runs of `scripts/try_discovery.py` against the local Halden stand-in, changing the prompt, checks and model settings between runs. Cost: $0.

| Run | Change before it | Spec stage | Result |
|---|---|---|---|
| 1 | first version | 313 s | 13 rules, 1 untraced; success goal invented (90%, the client said 70%); $8 fee missing |
| 2 | goals and amounts must trace to an answer | failed, 413 s | answers cut off: hidden reasoning used up the output limit |
| 3 | low reasoning effort; a cut-off answer goes to the next model | 70 s | 15 rules, all traced; time windows missing |
| 4 | window days required; people cited before the policy page | 13 s | 12 rules, all traced, all amounts and windows; reply style missing |
| 5 | unnumbered requirements asked for | 303 s | 14 rules, all traced; Gemini timed out and Groq was at its per-minute limit |
| 6 | none | 40 s | 19 rules, all traced; Gemini answered every call |

Kept: low effort for spec writing, and code checks (quote, number, amount) on every answer. The stand-in's people quote the rules word for word, so real interviews will be harder.

Two more runs on the morning of 16 Dec, now committing to a product repo: 179 s and 123 s for the spec stage. Both times Gemini failed first (timeout, 503), Groq asked us to wait 3 s and 28 s, and the slow OpenRouter fallback returned nothing usable. Change: building stages now wait up to 60 s for a limited model before using a weaker one; message reading still moves on at once. Not yet measured.

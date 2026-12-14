# Experiments

Each experiment: question, setup, result, decision.

| # | Date | Question | Setup | Result | Decision |
|---|---|---|---|---|---|
| E1 | 2026-12-15 | What are Groq's real free limits? | One tiny request per model with `scripts/probe_limits.py`, reading the `x-ratelimit-*` headers | gpt-oss-120b, gpt-oss-20b, qwen3.8-27b: each 100 requests/day and 8,000 tokens/min, counted per model; request allowance refills one every 14m24s (rolling, not midnight); llama-3.3-70b-versatile not available to this account (404) | Read and examine chains use all three Groq models (300 requests/day); pool counts Groq per model on a rolling 24 h window |

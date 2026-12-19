# Results

The tables from "Runs on Sim Hours" down are built by `scripts/build_records.py` from `ledger/`, `deliveries/`, `checks/` and `results/scores.json`. Sim Hours gives the scores; everything else is our own record.

## Routing changes

| When | Change | Reason | Measured effect | Source |
|---|---|---|---|---|
| 16 Dec | Low reasoning effort for writing the spec | Hidden reasoning used up the output limit and answers were cut off | From a failed spec after 413 s to 15 traced rules in 70 s | EXPERIMENTS E2, runs 2 and 3 |
| 16 Dec | Building moved from gpt-oss-120b to Haiku 5.5, thinking off | Groq's 8K tokens a minute is smaller than one build request, and its build got 4 of 11 cases right | 6 of 11 in 34 s for $0.003 | E3 |
| 16 Dec | Haiku replaced by DeepSeek V4.1 Flash | OpenRouter blocked our key for Anthropic and OpenAI models | Fell to 2 of 11, then back to 6 of 11 once the checks passed on the module's own error message | FAILURES F-OR1, E4 |
| 17 Dec | Blind builds from three model families instead of DeepSeek alone | All seven votes came from one model, so a shared misreading could pass | One stand-in rehearsal: 10 of 11 and 3 of 3. No like-for-like run against seven DeepSeek builds | E5, E6 |
| 17 Dec | Qwen3.8-27B removed from every route | 134 cut-off answers were each paid in full | Stopped a leak that had cost $3.66. The cap now counts cut-off answers | FAILURES F-COST1 |
| 18 Dec | A model rests for five minutes after two timeouts in a row | A build waited out one Gemini timeout after another | Not measured on its own | commit eb80500 |

**Still weak:** the spec stage tries free models first. In the 98-point Halden run it took 539 s for the first version, against 220 s in the 91-point run, where DeepSeek wrote it (`ledger/`, stage `mold`).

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

## Runs on Sim Hours

| Run | Scenario | Score | Product | Deliveries | Cost $ | Cost per delivery $ | Stage time s |
|---|---|---|---|---|---|---|---|
| 66349188ec91 | factory-contract-check | 0 | contract-check-shop-25b47a | 0 | 0.0000 | - | 3 |
| ba35ccc02199 | factory-contract-check | 73 | contract-check-shop-454115 | 1 | 0.0589 | 0.05892 | 775 |
| 9e10adc73fd6 | factory-contract-check | 100 | contract-check-shop-bf8c0e | 2 | 0.0053 | 0.00264 | 794 |
| 197c797cf613 | halden-trail | 78 | halden-trail-b256ec | 45 | 0.1485 | 0.00330 | 1885 |
| 011a305eb1fa | halden-trail | 62 | halden-trail-0f3902 | 5 | 0.0628 | 0.01256 | 695 |
| e640bf460e1a | halden-trail | 91 | halden-trail-ad49d5 | 51 | 0.0703 | 0.00138 | 844 |
| adb0cf319407 | factory-contract-check | 85 | contract-check-shop-4259c1 | 3 | 0.0357 | 0.01191 | 856 |
| bc865142da5c | factory-contract-check | 100 | contract-check-shop-d23287 | 3 | 0.0565 | 0.01882 | 1900 |
| 9f5720befe73 | factory-contract-check | 0 | contract-check-shop-fbd296 | 0 | 0.0000 | - | 22 |
| 9336a489c548 | halden-trail | 98 | halden-trail-54ec77 | 52 | 0.0587 | 0.00113 | 1156 |

Building cost $0.4966 over 187 stage runs. Reading customers' messages cost $0.0004 over 130 readings (`ledger/readings.jsonl`). Runs are named by the last part of their id.

## Per stage

| Run | Stage | Stage runs | Model calls | Tokens in | Tokens out | Cost $ | Seconds | Failed |
|---|---|---|---|---|---|---|---|---|
| 66349188ec91 | discover | 1 | 0 | 0 | 0 | 0.0000 | 3 | 1 |
| ba35ccc02199 | discover | 1 | 1 | 446 | 551 | 0.0000 | 162 | 0 |
| ba35ccc02199 | mold | 2 | 4 | 2153 | 646 | 0.0002 | 383 | 0 |
| ba35ccc02199 | examine | 2 | 4 | 5692 | 5918 | 0.0000 | 15 | 0 |
| ba35ccc02199 | plan | 1 | 1 | 747 | 3243 | 0.0016 | 16 | 0 |
| ba35ccc02199 | implement | 12 | 43 | 297767 | 88095 | 0.0572 | 166 | 0 |
| ba35ccc02199 | gate | 12 | 0 | 0 | 0 | 0.0000 | 19 | 0 |
| ba35ccc02199 | deploy | 2 | 0 | 0 | 0 | 0.0000 | 3 | 0 |
| ba35ccc02199 | release | 2 | 0 | 0 | 0 | 0.0000 | 11 | 1 |
| 9e10adc73fd6 | discover | 1 | 1 | 463 | 572 | 0.0000 | 283 | 0 |
| 9e10adc73fd6 | mold | 2 | 4 | 1839 | 881 | 0.0001 | 388 | 0 |
| 9e10adc73fd6 | examine | 2 | 3 | 4417 | 5032 | 0.0000 | 10 | 1 |
| 9e10adc73fd6 | plan | 1 | 1 | 767 | 1791 | 0.0009 | 21 | 0 |
| 9e10adc73fd6 | implement | 1 | 4 | 21924 | 7742 | 0.0043 | 43 | 0 |
| 9e10adc73fd6 | gate | 1 | 0 | 0 | 0 | 0.0000 | 6 | 0 |
| 9e10adc73fd6 | deploy | 1 | 0 | 0 | 0 | 0.0000 | 2 | 0 |
| 9e10adc73fd6 | release | 1 | 0 | 0 | 0 | 0.0000 | 41 | 0 |
| 197c797cf613 | discover | 3 | 2 | 4570 | 1057 | 0.0000 | 212 | 1 |
| 197c797cf613 | mold | 3 | 11 | 14510 | 16533 | 0.0076 | 911 | 0 |
| 197c797cf613 | examine | 3 | 20 | 66224 | 19128 | 0.0106 | 77 | 0 |
| 197c797cf613 | plan | 1 | 1 | 2181 | 3441 | 0.0018 | 26 | 0 |
| 197c797cf613 | implement | 12 | 43 | 539586 | 257843 | 0.1284 | 556 | 1 |
| 197c797cf613 | gate | 11 | 0 | 0 | 0 | 0.0000 | 96 | 0 |
| 197c797cf613 | deploy | 1 | 0 | 0 | 0 | 0.0000 | 2 | 0 |
| 197c797cf613 | release | 1 | 0 | 0 | 0 | 0.0000 | 5 | 0 |
| 011a305eb1fa | discover | 1 | 1 | 2485 | 726 | 0.0000 | 129 | 0 |
| 011a305eb1fa | mold | 2 | 5 | 5633 | 9755 | 0.0049 | 257 | 0 |
| 011a305eb1fa | examine | 2 | 14 | 47564 | 23835 | 0.0083 | 52 | 0 |
| 011a305eb1fa | plan | 1 | 7 | 18501 | 25072 | 0.0109 | 32 | 0 |
| 011a305eb1fa | implement | 2 | 17 | 163532 | 72529 | 0.0386 | 171 | 0 |
| 011a305eb1fa | gate | 2 | 0 | 0 | 0 | 0.0000 | 41 | 0 |
| 011a305eb1fa | deploy | 2 | 0 | 0 | 0 | 0.0000 | 4 | 0 |
| 011a305eb1fa | release | 2 | 0 | 0 | 0 | 0.0000 | 9 | 0 |
| e640bf460e1a | discover | 1 | 1 | 2477 | 642 | 0.0000 | 87 | 0 |
| e640bf460e1a | mold | 2 | 6 | 6916 | 10946 | 0.0055 | 254 | 0 |
| e640bf460e1a | plan | 1 | 7 | 21399 | 27750 | 0.0138 | 34 | 0 |
| e640bf460e1a | examine | 2 | 14 | 51574 | 21370 | 0.0110 | 290 | 0 |
| e640bf460e1a | implement | 2 | 16 | 168401 | 75297 | 0.0399 | 154 | 0 |
| e640bf460e1a | gate | 2 | 0 | 0 | 0 | 0.0000 | 16 | 0 |
| e640bf460e1a | deploy | 2 | 0 | 0 | 0 | 0.0000 | 3 | 0 |
| e640bf460e1a | release | 2 | 0 | 0 | 0 | 0.0000 | 5 | 0 |
| adb0cf319407 | discover | 1 | 1 | 503 | 614 | 0.0000 | 62 | 0 |
| adb0cf319407 | mold | 2 | 4 | 1412 | 767 | 0.0002 | 258 | 0 |
| adb0cf319407 | reading | 1 | 1 | 575 | 14 | 0.0000 | 4 | 0 |
| adb0cf319407 | samples | 2 | 4 | 2319 | 1366 | 0.0000 | 257 | 0 |
| adb0cf319407 | examine | 2 | 5 | 11430 | 9398 | 0.0008 | 25 | 1 |
| adb0cf319407 | plan | 1 | 7 | 10789 | 18467 | 0.0063 | 56 | 0 |
| adb0cf319407 | implement | 6 | 26 | 230693 | 50825 | 0.0284 | 182 | 0 |
| adb0cf319407 | gate | 3 | 0 | 0 | 0 | 0.0000 | 8 | 0 |
| adb0cf319407 | deploy | 1 | 0 | 0 | 0 | 0.0000 | 2 | 0 |
| adb0cf319407 | release | 1 | 0 | 0 | 0 | 0.0000 | 1 | 0 |
| bc865142da5c | discover | 1 | 1 | 503 | 631 | 0.0000 | 143 | 0 |
| bc865142da5c | mold | 2 | 4 | 1755 | 948 | 0.0002 | 616 | 0 |
| bc865142da5c | reading | 1 | 1 | 566 | 22 | 0.0000 | 7 | 0 |
| bc865142da5c | samples | 4 | 8 | 4552 | 2805 | 0.0000 | 687 | 0 |
| bc865142da5c | examine | 4 | 8 | 17503 | 14184 | 0.0011 | 65 | 1 |
| bc865142da5c | plan | 1 | 7 | 10710 | 14118 | 0.0049 | 25 | 0 |
| bc865142da5c | implement | 13 | 53 | 364091 | 92649 | 0.0504 | 299 | 0 |
| bc865142da5c | gate | 13 | 0 | 0 | 0 | 0.0000 | 46 | 0 |
| bc865142da5c | deploy | 2 | 0 | 0 | 0 | 0.0000 | 4 | 0 |
| bc865142da5c | release | 2 | 0 | 0 | 0 | 0.0000 | 8 | 1 |
| 9f5720befe73 | discover | 1 | 0 | 0 | 0 | 0.0000 | 22 | 1 |
| 9336a489c548 | discover | 1 | 1 | 2719 | 669 | 0.0000 | 100 | 0 |
| 9336a489c548 | mold | 2 | 6 | 8343 | 7484 | 0.0006 | 550 | 0 |
| 9336a489c548 | reading | 1 | 1 | 1246 | 111 | 0.0001 | 5 | 0 |
| 9336a489c548 | examine | 2 | 14 | 52382 | 30931 | 0.0044 | 149 | 0 |
| 9336a489c548 | plan | 1 | 7 | 18614 | 38900 | 0.0122 | 73 | 0 |
| 9336a489c548 | implement | 2 | 21 | 264186 | 113625 | 0.0414 | 236 | 0 |
| 9336a489c548 | gate | 2 | 0 | 0 | 0 | 0.0000 | 32 | 0 |
| 9336a489c548 | deploy | 2 | 0 | 0 | 0 | 0.0000 | 5 | 0 |
| 9336a489c548 | release | 2 | 0 | 0 | 0 | 0.0000 | 5 | 0 |

## Per accepted change

| Product | Version | Commit | Cost $ | Seconds, first stage to live | Run |
|---|---|---|---|---|---|
| contract-check-shop-454115 | 1.1.0 | c201dc98 | 0.0302 | 319 | ba35ccc02199 |
| halden-trail-0f3902 | 1.1.0 | 42c7d635 | 0.0254 | 164 | 011a305eb1fa |
| halden-trail-ad49d5 | 1.1.0 | 2ca8184f | 0.0254 | 155 | e640bf460e1a |
| contract-check-shop-d23287 | 1.1.0 | f8a05713 | 0.0302 | 2710 | bc865142da5c |
| halden-trail-54ec77 | 1.1.0 | 8d4bd888 | 0.0171 | 214 | 9336a489c548 |

## Per version served

| Product | Version | Deliveries | Handled | Deferred | Rejected | Middle s | Longest s |
|---|---|---|---|---|---|---|---|
| contract-check-shop-454115 | 1.0.0 | 1 | 1 | 0 | 0 | 33.8 | 33.8 |
| contract-check-shop-bf8c0e | 1.0.0 | 2 | 1 | 1 | 0 | 20.0 | 20.0 |
| halden-trail-b256ec | 1.0.0 | 45 | 19 | 26 | 0 | 20.0 | 20.1 |
| halden-trail-0f3902 | 1.1.0 | 5 | 1 | 4 | 0 | 19.0 | 20.0 |
| halden-trail-ad49d5 | 1.0.0 | 28 | 27 | 1 | 0 | 8.8 | 17.4 |
| halden-trail-ad49d5 | 1.1.0 | 23 | 18 | 5 | 0 | 5.9 | 20.0 |
| contract-check-shop-4259c1 | 1.0.0 | 3 | 1 | 0 | 2 | 269.1 | 275.1 |
| contract-check-shop-d23287 | 1.0.0 | 3 | 2 | 0 | 1 | 150.5 | 156.5 |
| halden-trail-54ec77 | 1.0.0 | 25 | 24 | 1 | 0 | 4.8 | 8.1 |
| halden-trail-54ec77 | 1.1.0 | 27 | 22 | 5 | 0 | 7.1 | 190.0 |

Times run from receiving a delivery to finishing it, so work held for a change order counts its wait.

## Gate

| Product | Version | Rules | Rules without a check | Checks | Verdicts | Upheld failures in the last | Disputed in the last | Planted bugs caught |
|---|---|---|---|---|---|---|---|---|
| contract-check-shop-4259c1 | 1.0.0 | 1 | 0 | 10 | 3 | 9 | 0 | 1 of 2 |
| contract-check-shop-454115 | 1.0.0 | 1 | 0 | 2 | 6 | 2 | 2 | not run |
| contract-check-shop-454115 | 1.1.0 | 2 | 0 | 2 | 6 | 2 | 2 | not run |
| contract-check-shop-bf8c0e | 1.0.0 | 1 | 0 | 2 | 1 | 0 | 2 | not run |
| contract-check-shop-d23287 | 1.0.0 | 1 | 0 | 11 | 6 | 10 | 0 | 0 of 1 |
| contract-check-shop-d23287 | 1.1.0 | 2 | 1 | 10 | 6 | 0 | 1 | not run |
| halden-trail-0f3902 | 1.0.0 | 18 | 2 | 34 | 1 | 0 | 1 | not run |
| halden-trail-0f3902 | 1.1.0 | 18 | 0 | 43 | 1 | 0 | 0 | not run |
| halden-trail-54ec77 | 1.0.0 | 17 | 1 | 43 | 1 | 0 | 5 | 4 of 10 |
| halden-trail-54ec77 | 1.1.0 | 17 | 1 | 50 | 1 | 0 | 0 | 6 of 10 |
| halden-trail-ad49d5 | 1.0.0 | 18 | 0 | 31 | 1 | 0 | 0 | not run |
| halden-trail-ad49d5 | 1.1.0 | 18 | 0 | 41 | 1 | 0 | 0 | not run |
| halden-trail-b256ec | 1.0.0 | 15 | 6 | 10 | 4 | 0 | 8 | not run |
| halden-trail-b256ec | 1.1.0 | 0 | - | 28 | 6 | 3 | 21 | not run |

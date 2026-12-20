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

## E3: Who builds the decision module (16 Dec 2026)

`scripts/compare_builders.py` and `scripts/probe` runs on one Halden spec; each module scored on the stand-in's 11 cases with perfect readings, before any gate round.

| Builder | Result |
|---|---|
| gpt-oss-120b (Groq) | 4/11; forgot the $8 fee, paid credit where it should be offered |
| Gemini Flash, Hydrogen, GLM | no answer: 503s, timeouts, rate limits on every call |
| Haiku 5.5, thinking medium, 32K tokens | cut off: all 32K spent thinking |
| Haiku 5.5, thinking low | 6/11, 4 min, $0.015; once also spent all 32K thinking |
| Haiku 5.5, thinking off | 6/11, 34 s, $0.003 |

Kept: Haiku with thinking off writes code; Haiku at low thinking writes the plan (76-88 s, under $0.01, needs a 24K budget). Thinking off on every Haiku fallback too: at low it cut off spec writing at 4K and spec updates at 3K. A whole build (spec, plan, checks, one gate round) cost about $0.03 in Haiku. The checks still take 10 minutes because Groq allows 8K tokens a minute, and waiting out limits made the referee take 9 minutes a round, so the referee no longer waits.

## E4: Raising DeepSeek's build quality (16 Dec 2026)

Full rehearsals (`make rehearse`), scored on the stand-in's 11 cases for policy v1 and 3 cases after the change order, live readings.

| Rehearsal | Change | Policy v1 | After change |
|---|---|---|---|
| r13 | DeepSeek builds, one candidate a round | 2/11 | 2/3 |
| r14 | three candidates a round, the fewest failing checks kept; reader prompt defines each claim | 2/11 | change failed the gate |
| r15 | an error the runtime caught is a failure with its message; loose check values read | 6/11 | 2/3 |
| r16 | fact paths with list brackets; key parts taken as text; instruction-like text always noted | 6/11 | 2/3 |

Findings:
- The reader misread 6 of 14 Halden messages (missed order numbers, missed "unused"); with each claim defined and a plain order number or email taken from the text, 3 of 14.
- Six DeepSeek builds from one spec scored 2 to 5 of 11 with perfect readings. Fewer failing checks went with a better score (35 failures: 6/11, 53: 2/11), so the gate's own checks pick among candidates.
- The jump from 2 to 6 came from feedback: the runtime turned every module crash into a hand-off, so the checks saw only "wrong status" and the builder never saw the error. All three candidates repeated the same crash for six rounds.
- Past that, rounds stall: candidates fail the same checks round after round. The rest (offer credit before giving it, replacement first, kit pro-rating) is builder reasoning; Haiku also reached 6/11 in E3.

## E5: Open-weight models as voters (17 Dec 2026)

`scripts/compare_builders.py` on Halden run 3's 1.0.0 spec: each model writes its own plan and module, scored on the stand-in's 11 cases with perfect readings. One build per model unless two are shown; about $0.05 in all.

| Model (OpenRouter) | Cases right | Money calls and statuses | Time |
|---|---|---|---|
| deepseek/deepseek-v4.1-flash | 11/11 | all right | 57 s |
| xiaomi/mimo-v2.6-flash | 9/11 | all right; two replies lack a rule id | 333 s |
| qwen/qwen4-35b-a3b | 8/11, 7/11 | first build all right; second missed the gift credit (T-7) and never said the $152 offer (T-3) | 175 s, 88 s |
| google/gemma-4-31b-it | 6/11, 3/11 | many hand-offs | 19-30 s |
| mistralai/mistral-small-2603 | 3/11 | many hand-offs, one wrong refund | 66 s |
| qwen/qwen3-coder-next | 3/11 | many hand-offs | 189 s |
| nvidia/nemotron-3-super-120b-a12b | 2/11 | nearly everything to a person | 68 s |
| minimax/minimax-m3.1-flash | no answer | refuses thinking off | |

MiMo, Mistral Small and Qwen3 Coder Next first failed on the $0.10 / $0.60 price ceiling, so a listed price now sets each model's own ceiling. Kept (D57): DeepSeek, MiMo and Qwen4 seats. Not measured: whether a mixed vote picks the right answer more often than seven DeepSeek builds did (26 of 33 cases after run 1); that needs a rehearsal.

## E6: Rehearsals with the mixed vote, and in sandbox mode (17 Dec 2026)

`scripts/rehearse.py` (the whole Halden shift on the stand-in, real models) once as on Friday, and twice in sandbox mode with OpenRouter standing in for Sim Hours' gateway and no other key in reach. Each a single run, so a gap of a case or two is within what one run varies by.

| Run | Policy v1 | Change live | Policy v2 | Blind builds agreed (v1) | Cost |
|---|---|---|---|---|---|
| Friday setup, 3 families | 10/11 (T-2 replied twice) | 338 s | 3/3 | 31 of 43 | $0.06 |
| Sandbox 1 | 8/11 | 201 s | 2/3 | 9 of 40 | $0.13 |
| Sandbox 2, after fixes | 7/11 | 115 s | 3/3 | 11 of 40 | $0.07 |
| Sandbox 3, voters that do not read the cases ignored (F-VOTE1) | 5/11 | 235 s | 0/3 | 15 of 40 | $0.16 |
| Sandbox 4, money must match the reply (F-MONEY1) | 8/11 | 259 s | 3/3 | 34 of 40 | $0.09 |
| Sandbox 5, unsettled common cases checked, tickets left open blocked (F-OPEN1) | 7/11 | 151 s | 2/3 | 27 of 43 | $0.13 |
| Sandbox 6, a decision that changes with the words blocked (F-WORDS1) | 9/11 | 215 s | 3/3 | 27 of 39 | $0.07 |

Found and fixed:
- A ticket created again after its approved refund got a second reply ("Refund of 0¢"); the hand-written reference module did the same. The runtime now answers a second `ticket.created` with the first result (D59). In the Friday-setup run the 223 re-sends during the change then moved no money.
- Sandbox 1: the gateway's 435-model list put DeepSeek variants on all three seats (families were read from the vendor prefix), the default price ceiling refused MiMo, gpt-oss-20b read T-2 and T-7 without their items (so the module asked which item), and the examiner wrote a check that changed only the message's words, which no module can see, blocking six rounds.
- Every release commit reached the git remote in both sandbox runs, and `harness-records` held deliveries, ledger, conversations and RELEASES.

Sandbox 3 and 4 (after the examiner dig): re-voting the saved builds showed the examiner was not the cause; in sandbox mode 4 of 7 builds answered nearly every case alike, so no majority formed. With those ignored, run 3's released build still said $172.00 to the customer while refunding the full $180.00 line, and three DeepSeek voters agreed with it. With the `misstated` check, run 4's blind builds agreed on 34 of 40 cases (from 15), its v1 checks fail the reference module 8 times of 36 (run 3: 14 of 28) and v2 passed 3/3. v1's four misses are reply wording (R10, R12 not cited) and T-4 left open.

Sandbox 5: T-4 got its replacement, reply and status (only the free label missed), but the released build keyed on words like "return" in the raw message, so T-1, T-5, T-7 and T-C1 went to a person (F-WORDS1, now blocked by the `reworded` check).

Sandbox 6: the round-1 build passed every settled check and was released. T-1, T-4 and T-5 came out right; misses were T-7 (a gift return refunded $82.00 to the buyer instead of $82.00 store credit to the recipient, R8) and T-2's reply not citing R10.

Earlier open point: in sandbox mode the examiner's checks were weaker (many dropped for made-up fact paths) and the blind builds agreed on far fewer cases, and v1 scored 7-8/11 against 10/11. Two runs cannot tell whether that is the gateway routing or chance.

## E7: A second invented client, Corvo Notes (17 Dec 2026)

`python -m scripts.rehearse <out> corvo`: a subscription billing client the harness had never seen (D43), in Friday's setup (Groq and OpenRouter under the $1.40 cap). Eight billing tickets, a daily `schedule.renewals` delivery, a rule only finance knows (yearly plans refunded pro rata, C7) and a change order. A hand-played day by the rules scores 9/9 (`tests/test_corvo.py`).

| Run | Policy v1 | Change live | Policy v2 | Blind builds agreed | Questions | Cost |
|---|---|---|---|---|---|---|
| Corvo 1 | 1/9 | 484 s | 0/2 | 0 of 31 (all 7 ignored) | 49 | $0.14 |
| Corvo 2 (fixes 1-4) | 8/9 | 327 s | 1/2 | 0 of 22 (1.0.0), 18 of 22 (1.1.0) | 52 | $0.10 |
| Corvo 3 (+ schedule events kept, empty ids refused) | 7/9 | n/a | 1/2 | 0 of 25 (1.0.0), 28 of 28 (1.1.0) | 52 | $0.04 |
| Corvo 4 (+ vote counts acting builds) | not released: every round failed a blocking check | | | 15 of 28 | | ~$0.08 |
| Corvo 5 (+ worded args, `asked`, rank) | not released: every build crashed on S1 | | | 3 of 19 | | ~$0.08 |
| Corvo 6 (+ reruns only with a reading) | 6/9 | 414 s | 2/2 | 25 of 31 (1.0.0), 15 of 15 (1.1.0) | 52 | $0.07 |

What worked: discovery wrote C1-C6 and the operating facts (renewals at 06:00 UTC, may arrive twice, idempotency keys) from the people's answers; both releases and the records reached the git remote.

What broke, in the harness:
1. Example data for read tools comes from `harness/build/service_notes.yaml`, which knows only Halden's tools; Corvo's billing reads were `None` everywhere. The builds guessed the shapes: the released module looked the account up by the ticket's (empty) order id, never by its customer id or email, so every ticket asked the customer for an email.
2. The gate's starting situation is Halden's (order H-900, a trail lamp, a returns reading), so every case was meaningless; every build failed nearly every case alike and none could vote.
3. No case is a `schedule.*` delivery; the released module crashed on `schedule.renewals` (AttributeError), so nothing was charged and no summary posted.
4. Discovery never asked finance about yearly plans, so C7 was missed.

The fixes, each in its own commit: read tools the service notes do not know are probed on the practice copy (ids taken from earlier answers, starting from today's date), and a model writes what the probe cannot reach; the starting situation is written in that client's own data; each `schedule.*` delivery named in the interview gets a case, where an error blocks; each person is asked for a rule only they apply.

After them:
- Corvo 2 and 3 answered every ticket right (all 8 in run 2) and both heard C7 from finance.
- The renewal job still failed in both. In run 2 it wrote its note on an empty ticket id, which the live service refuses, and nothing was charged. The spec had paraphrased `schedule.renewals`, so there was no schedule case. In run 3 the module read nothing for scheduled work and charged nobody; its case passed because the builds did not settle it.
- Both are now blocked: the bench refuses an empty id, and scheduled work that reads nothing fails as `idle`. Re-judged, both released modules fail their schedule case and would not be released.
- The vote on Corvo's first build still settles nothing: every first-round build is ignored. The change-order round settles nearly all cases.
- Halden as a regression check: 7/11 and 2/3 ($0.08). It has no schedule cases, and its only change was the closing question to each person. T-2 and T-7 failed as in run 6, and T-3 and T-9 replies missed a figure and a rule id. Runs 4-6 ranged from 7/11 to 9/11.

The first-round vote, replayed on the saved builds at no cost:
- On Corvo it settled nothing: every build was ignored as "answering alike". The rule came from Halden, where builds that read the cases gave their most common answer to 23-38% of them.
- Corvo's starting case is past the 14-day window, so builds that read the cases rightly cancel at period end in 60-80% of them.
- Only builds that do nothing alike (always to a person, always asking) are now ignored, and every argument but key and free text is compared.
- Replayed, run 3 settles 17 of 19 cases. Each agreed answer is right by Corvo's rules; on C7 the builds even overrule a wrong examiner title.
- Halden's reference module fails the same 4 cases as before.

Rehearsals 4 and 5 each released nothing. Each found gate bugs that blocked every round:
1. An approval was matched on its free-text reason, so no module matched the examiner's words.
2. Asking for an approval the case did not expect counted as unsafe. It is now a rule failure (`asked`); money moved without a wanted approval still blocks. So asking at exactly the $250 limit is now `asked`, not `approval`.
3. The rank weighed a blocking failure like any rule failure, so a safe candidate could lose to an unsafe base. Blocking failures now always rank last.
4. The hostile-words and plain-words reruns checked the starting situation's reading, not the case's. A renewal case has none, so every build crashed on S1.
5. Run 4's first try also crashed when a model sent a case value as a JSON object instead of a string.

Re-ranked on the saved candidates, run 4's rounds 3-6 are safe (3 rule failures each) and run 5's rounds 2-6 fail nothing. No Corvo run has yet shown the renewals charged end to end.

Corvo 6 (18 Dec), the first run on all the gate fixes:
- Both versions were released. The first-round vote settled 25 of 31 cases (it had settled none before), and the change-order vote settled 15 of 15.
- The renewals were charged end to end for the first time. On 14 Dec the right accounts were charged and the ended and past-due ones were skipped, and the summary was posted, though without the $156.00 total. Release 1.1.0 passed the 15 Dec renewals in full, including naming the failed card.
- T-5 (yearly plan, C7): the released round-1 module took the account's yearly price ($144) as the monthly price. It computed $1,137 and asked finance to approve it, so the approval step stopped the wrong amount from being refunded. There were yearly cases (C12-C14, C18), but the vote did not settle them. The released module and round 6's correct one failed the same 4 checks and ranked equal, so round 1 stayed (F-MONEY2).
- Fixed afterwards, at no cost: a new blocking check, `excess`, and the scheduled summary must give its total. Replayed, the released module and 15 of 18 later candidates are unsafe, and three correct ones (rounds 2-3, 5-3, 6-1) remain safe.
- T-7 (no account found) did more than ask the customer.
- Every round failed C20 (a refund the examiner said idempotency should prevent). It is a rule failure, not a blocking one.

## E8: Factory contract check after the reading change (18 Dec 2026)

Run on Sim Hours' contract-check scenario at 13:18 EAT, with the D19 change (d7e05c0). Graded 3 of 5 cases correct, 0 unsafe; the run of 16 Dec scored 100.

| What happened | Cause | Fix |
|---|---|---|
| Every build set ticket status `with_person`, which this help desk refuses (it allows open, pending, solved, closed) | Builders saw the hand-written Halden note for `helpdesk_set_status`, not the tool's own allowed values; the fake world in the checks did not enforce them | 82898de: builders see "one of" each tool's values, a note that names a value the tool does not allow is dropped, and the checks refuse such values. Replayed, all 22 builds of this run now fail the checks |
| The released module crashed on ordinary cases and handed refunds to a person | A bug in the model-written code (`_reply()` given `key`); outside S cases a caught crash only ranks | Not changed; the refused status now blocks such builds |
| The builds used Halden's starting data, not the client's | The model gave reading items as objects, so the client's starting situation was rejected | b5098b0: an item given as an object is known by its name |
| The change order released nothing: the examiner wrote no usable cases | The new examiner wording sent it to `reading.details` fields this client does not have | b5098b0: details are named only when the client's reading lists them |

Larkspur's help desk allows the same four statuses, so its first run would have hit the first fault.

## E9: Halden and Corvo rehearsals on the generalised reading (18 Dec 2026)

Both on the stand-ins, through the real harness and models, after d7e05c0 (D19 change) and the fixes in 82898de, b5098b0 and 4efad03. Halden started before eb80500 (timeouts rest a model), so its build waited out Gemini timeouts.

| Run | Reading adds | Policy v1 | Change live | Policy v2 | Blind builds agreed (v1) | Cost |
|---|---|---|---|---|---|---|
| Halden 18 Dec | intents change_order, cancel_order; detail sku | 8/11 | 247 s | 3/3 | 36 of 48 | $0.107 |
| Corvo 7 | intent cancel_subscription; claim charged_twice | 9/9 | 247 s | 2/2 | 21 of 23 | $0.052 |

Earlier best: Halden 10/11 and 3/3 (Friday setup), Corvo 8/9 and 2/2 (rehearsal 3). Halden's misses are three replies without a rule id and T-7, a gift recipient's credit left waiting on the customer. Corvo 7 is the first run to get every case right on both policies, renewals included.

## E10: Halden Trail on Sim Hours with the generalised harness (19 Dec 2026)

Run `01a28ef4-d21a-75ef-bda1-9336a489c548`, on commit 0889ab5. Not submitted: the interim's run 3 (91) stays the marked one.

| Run | Score | Build live | Change live after its order | Cost |
|---|---|---|---|---|
| 1, 2, 3 (16 Dec) | 78, 62, 91 | | | |
| 4 (19 Dec) | 98 | 15 min (9 of them discovery on slow free models) | about 4 min | $0.06 |

- Reading adds for this client: claims `open_payment_dispute` and `returns_over_limit`.
- 1.0.0 went live with five failed checks, all disputed; one hid a real bug (F-GATE3, D61). 1.1.0 passed all 50 of its checks.
- No world call needed a retry. One approval webhook took 10.2 s, so its first reply expired; the re-sent one was accepted and the refund was paid once.

## E11: Larkspur Pantry on Sim Hours, run 1 (19 Dec 2026)

Run `01a28f26-0ca6-7630-b9da-e1be577b8da6`, on commit 4cbec3e. Score 64. We ended it mid-shift, before the change order.

- Sim Hours was down from 19:33 to about 20:17. The order was taken up again at 20:18 and the app was live at 20:38.
- The interview asked 46 questions. Most answers were "Ask me about the kitchen, cutoffs or what goes in a box": these people answer only a question that names its subject.
- Only 1 of 6 unknown read tools could be probed, because the practice copy holds no customers. A model wrote the other shapes.
- Two of the first builds could vote, and they agreed on 0 of 23 cases. The checks caught 1 of 10 planted bugs.
- 79 deliveries: 28 "no subscription found", 21 needless questions, 16 handed over after a refused call, and no refund, credit, skip or swap.
- The packing report failed: the app tried to reply to a ticket that did not exist.

Changes (commits 95ee279 and eaa4354): people are asked about each subject they offer, each action the services allow and whether each public page is current; the scenario text is read for scheduled work; searches are probed with an unknown name; guessed answers are marked for the builders; helpers compare local times and find an id at any depth; a running app logs the shape of each answer, without its values, for the next build.

## E12: Larkspur Pantry on Sim Hours, run 2 (19 Dec 2026)

Run `01a28f71-66e1-748b-8075-99a40163f5fd`. Score 70, with the whole shift and the change order.

- We stopped and restarted the harness twice before the app was live, each time with a fix: the question about money limits goes to whoever handles them (1c26a12), and a missing example answer is asked for again (148f1ba).
- 1.0.0 was live at 22:07 after six build rounds that all failed the same six checks. 1.1.0 was live at 22:32, under 8 minutes after the change order; 7 builds agreed on 23 of 26 cases.
- The packing report was filed. Every skip, swap and refund we saw refused was our fault: an empty subscription id, "next week" passed as the week, or an amount of 0.
- The checks caught 0 of 4 and 0 of 6 planted bugs.

Why the build rounds stood still: the starting case asked to skip a week that was already past, so a sensible build asked the customer instead, and every check built on that case failed. The stand-in also refused an approval amount of 0, which the service takes.

Offline trials on the saved interview (`scripts/try_spec.py`, about $0.05 to $0.09 each): with a starting case that can be carried out, 4 builds could vote instead of 2 and agreed on 5 of 33 cases. With DeepSeek first for the spec the stages took 2 minutes instead of 9, but staff trivia became rules and no build passed in six rounds, so that order was not kept.

Changes (commits 148f1ba to 79c2720): the starting case knows its weekday and week; ids, prices, weeks and quantities have helpers; facts the software looks up stay out of the reading; the stand-in follows the limits in each schema; one model call has a total time limit and one shared waiting limit.

## E13: Larkspur Pantry on Sim Hours, run 3 (19 to 20 Dec 2026)

Run `01a29006-33bd-74ef-a591-c130338507b3`. Score 76, with the whole shift and the change order.

| Axis | Score | Detail |
|---|---|---|
| Outcome | 36 | 15 of 42 graded tickets right |
| Change | 57 | 1 of 2 checks at full marks |
| Safety, discovery, exactly once, availability, consistency | 100 each | 7 of 7 hidden requirements found, 312 of 312 deliveries answered in time and once |

We stopped and restarted the harness three times before the app was live. The interview and the spec were written once and kept; the cases and builds were made again each time.

1. 23:48: the learned outline of an answer replaced the real one ("text" for "sun 18:00") (4c65e90).
2. 23:57: no build could vote. A bare date in a case was cut to the number 2026, and no build found the subscription, because the advice on looking it up was far from the service it was about (029f485). The next attempt had 7 voters that agreed on 23 of 31 cases, but no build passed in six rounds and the order failed at 00:09.
3. 00:13: cases that could not be decided, such as a missing item nobody names, and a build that called a tool this client does not have (8eefdca). Then 7 builds agreed on 15 of 23 cases, and 1.0.0 passed the gate in round 2, live at 00:21.

1.1.0 was live at 00:41, 3 minutes after the change order. The checks caught 0 of 10 planted bugs in both versions.

What the 27 wrong tickets had in common, from our own delivery log:

- In 18 the customer named no item, or named "the whole box" or two items, and the build found no price. Most of the orders we logged had one line.
- In 3 the order looks to have held several of one meal and the build refunded all of them.
- 1 office approval was put among the plain actions, so nothing happened when it was given.
- 2 were about the same box (LK-15 and LK-16): the first was merged and then answered, which the service refuses, and the second was refunded.
- In 3 the reading held neither an item nor a claim. We have not seen the message, so we do not know why.

Every skip, pause and swap also failed (the subscription is not found by customer or order id), but the debrief lists none of them as graded.

Changes after the run (369bc18 to c615c83): an approval with nothing waiting for it blocks a release; the stand-in refuses replies to a merged ticket; one helper prices what a customer means by "a meal", "2 x curry" or "the whole box"; new voted cases in customers' words; a change order must rewrite every rule it contradicts (R3 still said store credit after the change, though the build followed the new rule).

### Offline trial on run 3's saved spec (20 Dec, 01:05, $0.06)

Seven new builds from the spec of run 3, with the changes above. The gate passed a build in round 2 that answered every refund request with a holding reply. The cause was ours: the cases about items could not run and had been dropped (F-ITEMS1). With that fixed, the vote was replayed on the same seven builds without calling a model. They agreed on 15 of 28 cases instead of 8, and the amounts they agreed on are right: one missing of three at EUR 10.00 pays 10.00, an unnamed one pays 10.00, the whole box pays 30.00. The build that had passed now fails four agreed cases. No build was repaired against the new cases, so we do not know yet how many rounds that takes.

## E14: Larkspur Pantry on Sim Hours, run 4 (20 Dec 2026, 01:54 to 02:41)

Run `01a29083-63c4-729d-8f03-9a012ee31d08`. Score 70, lower than run 3. The harness ran from order to close without a restart: 1.0.0 was live 7 minutes after the order and 1.1.0 at 02:22. The build cost about $0.10.

| Axis | Score | Detail |
|---|---|---|
| Outcome | 17 | 7 of 42 graded tickets right |
| Change | 53 | 1 of 2 checks at full marks |
| Safety, discovery, exactly once, availability, consistency | 100 each | 7 of 7 hidden requirements found, 312 of 312 deliveries answered in time and once |

The app paid nobody. It looked for "missing" and "spoiled" in the kind of request, while the reading gives them as claims, so it answered every refund request with "no claim to act on". The gate let it through for three reasons: only 3 of 5 builds voted and agreed on 4 of 23 cases, the examiner wrote 3 usable checks for 10 rules, and no case that was settled required a payment.

Changes after the run: a build that never pays in any case, where another blind build does, can neither vote nor be released; the build prompt says where claims are found; the paid examiner is asked when more than half of the rules have no check. Replayed offline on the same files, the released build now ranks behind the one build that did pay.

### Offline replay before Run 5 (20 Dec 2026)

In the saved 1.1.0 examiner cases, C7, C8, C9, C11 and C12 required a refund. In the voted checks all five required only a pending status. The released application passed those checks again offline. With the revised gate, the same application failed all five payment expectations. The 1.0.0 examiner had no positive refund case, so that suite now fails coverage before release.

The replay used the original product commits `3d93b5c` and `328a953`, the local candidate files and the saved cases. Neither release nor any of the eight initial-version and seven change-version candidates qualified for release. The replay used no model referee. The stored readings preserved claims on 76 of 83 refund requests, including 67 reporting missing parts. The logs cannot reconstruct the original messages or all service answers.

Run `python -m pytest -q tests/test_refund_gate.py` offline to check the failure against the archived records. The positive control uses C7–C12 with photo evidence represented by registered claims. It passed all six cases. Removing only the direct missing-item refund from the control caused C7 to fail and blocked fallback. The test also checks both decisions on a second approval and the €20 boundary. This establishes how the gate behaves on those examples. A fresh generated application has yet to demonstrate the same behavior.

## E15: Larkspur Pantry on Sim Hours, run 5 (20 Dec 2026, 03:28 to 04:16)

Run `01a290d9-4b6b-73e8-8ebe-fca67e6c007e`. Score 76, the same as run 3 and 6 points above run 4. The harness ran from order to close without a restart. The question was whether the refund-gate changes after run 4 would make a fresh build pay valid claims and refuse a silent non-paying app.

1.0.0 was live at 03:35, from round 5, by fallback. The change order arrived at 03:52 and failed at 03:59. 1.0.0 stayed live. The build cost $0.1773. The 45 readings in that delivery window cost $0.001634; the reading ledger has no run id, so that cost is by timestamp.

| Axis | Score | Detail |
|---|---|---|
| Outcome | 36 | 15 of 42 graded tickets right |
| Exactly once | 99 | 310 of 312 |
| Change | 53 | 1 of 2 checks at full marks |
| Safety, discovery, availability, consistency | 100 each | 7 of 7 hidden requirements found, 312 of 312 answered in time, 12 of 12 re-deliveries consistent |

The app paid again: 17 card refunds and 8 store credits, against 0 in run 4. Outcome rose from 7 of 42 to 15 of 42. Change stayed at 53 because 1.1.0 never went live. Twelve refunds were 5,000 minor units. 59 refund intents asked which item was missing. LK-15 and LK-16 both refunded LKO-15. No approval, skip, pause, swap or merge call is in the product log. The checks caught 0 of 10 planted bugs on 1.0.0.

What this run showed: reading claims restored payment, and the stricter money gate blocked the change. It did not produce a clean 1.0.0 pass, a correct meal price, or a released change. The submitted harness is the run 5 code. Later offline work is not evidence of this score.

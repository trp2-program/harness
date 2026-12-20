# Claims

Each claim names the file that backs it. Scores come from Sim Hours; the rest is our own record.

## What we claim

| # | Claim | Backed by |
|---|---|---|
| 1 | The harness took Halden Trail from order to close four times, scoring 78, 62, 91 and 98. The 91 is the submitted interim run; the 98 was a later test and is not submitted | `results/scores.json`, RESULTS.md |
| 2 | Every release commit was made by the harness's GitHub App, names its issue and run, and has a ledger row | RELEASES.md, `ledger/`, the product repositories |
| 3 | The submitted Halden run answered 51 tickets, approvals and re-sent tickets (refund notices not counted), each recorded with the version that served it | `deliveries/01a28045-8863-7450-8e98-e640bf460e1a.jsonl` |
| 4 | In the two best Halden runs the change was live 155 s and 214 s after work on it began | RESULTS.md, "Per accepted change" |
| 5 | Building a Halden product cost $0.06 to $0.15 in model calls, the change included where one was released | RESULTS.md, "Runs on Sim Hours" |
| 6 | Builders never see the checks: a builder is a model call without tools and gets only hints | `harness/build/builder.py`, `Verdict.hints` in `harness/build/gate.py` |
| 7 | The fixed runtime answers a repeated delivery from its first result, and it sends an idempotency key with each mutating service call. That stops the same request from being applied twice. It does not treat two different tickets about the same order as one complaint | `runtime/app.py`, `runtime/executor.py`, `deliveries/01a290d9-4b6b-73e8-8ebe-fca67e6c007e.jsonl` |
| 8 | Planted bugs are recorded per release since 18 Dec. In the latest Halden run the checks caught 4 of 10 in 1.0.0 and 6 of 10 in 1.1.0. In Larkspur run 5 the checks caught 0 of 10 on the released 1.0.0 | `checks/halden-trail-54ec77/*/mutations.json`, `checks/larkspur-pantry-786ab8/1.0.0/mutations.json` |
| 9 | Larkspur run 5 scored 76, the same as run 3. The harness ran without a restart. Version 1.0.0 was released from round 5 by the safe fallback. Version 1.1.0 was generated and never released | `results/scores.json`, `results/larkspur-run-5.json`, RELEASES.md, `ledger/01a290d9-4b6b-73e8-8ebe-fca67e6c007e.jsonl` |
| 10 | The run 5 interview asked 53 questions and read 2 policy pages | `conversations/larkspur-pantry-786ab8/larkspur-order-1.jsonl` |

## Known gaps

**Checks and gate**
- **The checks miss about half of the planted bugs** (10 of 20 caught in the latest Halden run). In Larkspur run 5 they caught 0 of 10 on the released 1.0.0, including a one-dollar rise of the approval limit. Releases before 18 Dec have no planted-bug record.
- **Some rules have no check.** RESULTS.md counts them per release and `checks/<product>/<version>/RULES.md` names them. Larkspur run 5 version 1.0.0 has four: R31-2, R16, R29 and R52.
- **A build can go live with failed checks** when the second model disagrees with them, or when no round passes and the failures are not about safety. The two contract-check releases of 18 Dec (1.0.0 of each) went live with 9 and 10 upheld failures. Halden 1.0.0 of 19 Dec went live with five disputed ones, and one was a real bug (FAILURES F-GATE3). The gate has since been tightened, and no Halden run has tested that yet.
- **The examiner is not always a different model.** In Halden runs 1 to 3 DeepSeek, the builder, also wrote some or all of the checks. The ledger's `examine` rows show which model answered.
- **Votes can share a mistake.** If builds from two families misread a rule alike, the wrong answer becomes the check.

**Live operation**
- **Tickets wait during a change.** They are held for the new version, and the longest recorded wait is 467.2 s (RESULTS.md, "Per version served"). A client whose deadline is shorter would see a late or deferred answer.
- **The first Halden run never released its change,** and deferred 26 of 45 deliveries.
- **Two contract checks scored 0.** On 19 Dec one failed world call ended the order. Calls are retried since commit 0889ab5.
- **Everything runs on one laptop.** If it sleeps, the harness stops until it is started again.

**How general it is**
- **One general part was changed after we saw Friday's client.** On 18 Dec we read Larkspur Pantry's service list, saw subscription requests the message form could not express, and let each client's spec add its own intents, claims and fields (commits d7e05c0, 82898de, b5098b0). No Larkspur rule is written into the harness. Commits after that were made knowing which client was next.
- **We changed the harness again after watching Larkspur run 1 (64).** Its app handled 79 deliveries without one refund, credit, skip or swap. We ended the run and fixed the interview, the handling of unknown services, local times and scheduled work (commits 95ee279, eaa4354). The fixes name no client, but Larkspur run 2 is not a first look at that client.
- **Runs 2 (70) and 3 (76) were steered too.** We stopped and restarted the harness with fixes while it was still building, twice in run 2 and three times in run 3 (EXPERIMENTS E12, E13). In run 3, 15 of 42 graded tickets ended right.
- **Run 4 (70) ran without a restart and did worse.** Its app paid nobody, and our gate passed it (EXPERIMENTS E14). How good the app is still varies a lot from one build to the next.
- **Run 5 (76) paid refunds again and still scored no higher than run 3.** Only 15 of 42 graded tickets were right. The released 1.0.0 never passed the gate: rounds 1 to 4 failed a forbidden check, round 5 failed only rule checks, and round 6 left no saved verdict, so the round 5 module went live by fallback (`checks/larkspur-pantry-786ab8/1.0.0/verdict-*.json`, RELEASES.md commit `ca9b66a`). A ledger row whose gate stage says `ok` only means the stage finished.
- **The run 5 change order never went live.** All six 1.1.0 rounds failed a blocking approval or money check (`checks/larkspur-pantry-786ab8/1.1.0/verdict-*.json`). The change checks included contradictory fixtures: C11 asked for 41,950 while the order total, paid, credited and remaining amounts were all 18,150, and the claimed chicken and risotto lines priced to 14,950; C12 set paid, credited and remaining all to 4,700. The last candidate asked for 2,800 on C11. Both the fixture and the candidate were wrong. After the change failed, 1.0.0 kept issuing store credit for spoiled items with a photo (`results/larkspur-run-5-actions.json`, LK-23 and later).
- **Run 5 money handling was incomplete.** The product log records 17 card refunds and 8 store credits, and no approval request (`results/larkspur-run-5-actions.json`). Twelve of those refunds were 5,000 minor units. 59 of 84 refund intents asked which item was missing. LK-15 refunded 5,000 on order LKO-15 and LK-16 refunded 900 on the same order. The official grade marked exactly-once 310 of 312. No skip, pause, swap or merge call appears in that log.
- **A later Larkspur attempt, run 6, never released 1.0.0.** Its six gate rounds all failed a blocking check, so the shift did not start. That attempt is not part of the run 5 records above, and its stage cost is left out of RESULTS.md.
- **Only two kinds of client have been rehearsed:** returns and subscription billing. The second scored 9 of 9 and 2 of 2 in its last rehearsal, after six earlier ones that each broke something (EXPERIMENTS E7, E9).
- **The stand-in and its people are ours,** and they speak more plainly than real clients.

**Records**
- **The ledger covers Sim Hours runs only.** Rehearsals and experiments cost far more: the first OpenRouter key was charged $7.53 by 17 Dec, $3.66 of it by one mistake (FAILURES F-COST1). The published Sim Hours build cost through run 5 is $1.2801. That is not the OpenRouter account total.
- **Reading costs have no run id.** The 45 readings added after run 4 fall inside the run 5 delivery window and cost $0.001634. That attribution is by timestamp.
- **The run 5 official axes in `results/larkspur-run-5.json` are a local transcription** of the grade read after `run_ended`. They are not a Sim Hours machine export. The dashboard debrief was behind a login in this session, so the axes were not re-fetched.
- **The local orders table keeps one row per order id.** A later Larkspur attempt reused `larkspur-order-1`, so the run 5 new-product order row is no longer in `state/harness.db`. The release row, ledger, deliveries and product repository still identify run 5.
- **A person steered the harness between runs,** fixing it after each one. Product code was written only by the harness.

## To a client deciding whether to trust this

It is good at what can be checked: it answers a repeated delivery from the first result, and it records which version made each decision. A payment above the approval limit is supposed to wait for a person; Larkspur run 5 recorded no approval request. It is weakest where your rules are unusual and nobody mentioned them, because a rule nobody states is never checked.

Before giving it real money, do three things:
1. **Read the spec.** Each rule names who said it, and assumed rules are marked.
2. **Check the money rules yourself,** above all the limits and dates. Our own checks caught half of the bugs we planted in the latest Halden run, and none of the ten planted in Larkspur run 5.
3. **Start with a low approval limit,** so that a person sees the larger payments for the first weeks.

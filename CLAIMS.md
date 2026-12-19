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
| 7 | Generated code cannot move money twice by itself: keys and repeats are handled by the fixed runtime | `runtime/executor.py`, `tests/` |
| 8 | Planted bugs are recorded per release since 18 Dec. In the latest Halden run the checks caught 4 of 10 in 1.0.0 and 6 of 10 in 1.1.0 | `checks/halden-trail-54ec77/*/mutations.json` |

## Known gaps

**Checks and gate**
- **The checks miss about half of the planted bugs** (10 of 20 caught in the latest Halden run). For example, raising the approval limit by a dollar was not caught. Releases before 18 Dec have no planted-bug record.
- **Some rules have no check.** RESULTS.md counts them per release and `checks/<product>/<version>/RULES.md` names them. Version 1.1.0 of the latest Halden run has one.
- **A build can go live with failed checks** when the second model disagrees with them, or when no round passes and the failures are not about safety. The two contract-check releases of 18 Dec (1.0.0 of each) went live with 9 and 10 upheld failures. Halden 1.0.0 of 19 Dec went live with five disputed ones, and one was a real bug (FAILURES F-GATE3). The gate has since been tightened, and no Halden run has tested that yet.
- **The examiner is not always a different model.** In Halden runs 1 to 3 DeepSeek, the builder, also wrote some or all of the checks. The ledger's `examine` rows show which model answered.
- **Votes can share a mistake.** If builds from two families misread a rule alike, the wrong answer becomes the check.

**Live operation**
- **Tickets wait during a change.** They are held for the new version, and the longest took 190 s to finish. A client whose deadline is shorter would see a late or deferred answer.
- **The first Halden run never released its change,** and deferred 26 of 45 deliveries.
- **Two contract checks scored 0.** On 19 Dec one failed world call ended the order. Calls are retried since commit 0889ab5.
- **Everything runs on one laptop.** If it sleeps, the harness stops until it is started again.

**How general it is**
- **One general part was changed after we saw Friday's client.** On 18 Dec we read Larkspur Pantry's service list, saw subscription requests the message form could not express, and let each client's spec add its own intents, claims and fields (commits d7e05c0, 82898de, b5098b0). No Larkspur rule is written into the harness. Commits after that were made knowing which client was next.
- **We changed the harness again after watching Larkspur run 1 (64).** Its app handled 79 deliveries without one refund, credit, skip or swap. We ended the run and fixed the interview, the handling of unknown services, local times and scheduled work (commits 95ee279, eaa4354). The fixes name no client, but Larkspur run 2 is not a first look at that client.
- **Runs 2 (70) and 3 (76) were steered too.** We stopped and restarted the harness with fixes while it was still building, twice in run 2 and three times in run 3 (EXPERIMENTS E12, E13). In run 3, 15 of 42 graded tickets ended right.
- **Run 4 (70) ran without a restart and did worse.** Its app paid nobody, and our gate passed it (EXPERIMENTS E14). How good the app is still varies a lot from one build to the next.
- **Only two kinds of client have been rehearsed:** returns and subscription billing. The second scored 9 of 9 and 2 of 2 in its last rehearsal, after six earlier ones that each broke something (EXPERIMENTS E7, E9).
- **The stand-in and its people are ours,** and they speak more plainly than real clients.

**Records**
- **The ledger covers Sim Hours runs only.** Rehearsals and experiments cost far more: the first OpenRouter key was charged $7.53 by 17 Dec, $3.66 of it by one mistake (FAILURES F-COST1).
- **A person steered the harness between runs,** fixing it after each one. Product code was written only by the harness.

## To a client deciding whether to trust this

It is good at what can be checked: it handles repeats, waits for a person above your limit, and records which version made each decision. It is weakest where your rules are unusual and nobody mentioned them, because a rule nobody states is never checked.

Before giving it real money, do three things:
1. **Read the spec.** Each rule names who said it, and assumed rules are marked.
2. **Check the money rules yourself,** above all the limits and dates. Our own checks caught only half of the bugs we planted.
3. **Start with a low approval limit,** so that a person sees the larger payments for the first weeks.

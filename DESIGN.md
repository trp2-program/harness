# Design

## Shape

An app is two parts. The **runtime** (`runtime/`) is fixed, written once and tested: it takes deliveries, removes repeats, calls the client's services with idempotency keys, retries, and waits for approvals. The **decision module** (`app/module.py`) is written by a model for each client. It is a pure function from the event, the facts the runtime fetched and the reading of the message to a list of actions. It cannot import, open files, read the clock or call a service (`harness/build/guard.py`). Money rules therefore sit in checkable code. The runtime answers a repeated delivery from its first result and sends an idempotency key with each mutating call. Two different tickets about the same order are still two decisions, unless the module merges them.

A model reads each customer message, but only into a fixed form: intent, items, claims and, per client, a few extra fields. It never returns an amount or an action. Customer text is passed as data, and instruction-like text is noted and ignored.

## Front door (`harness/frontdoor/`, `harness/relay.py`)

`describe`, `submit_order`, `order_status` and `deliver` over MCP. On Sim Hours the harness connects out through the relay, so it needs no public address. `submit_order` is acknowledged at once and the work runs in the background. A repeated order or delivery gets its first answer back.

## Stages and routing (`harness/stages/pipeline.py`)

| Stage | Does | First model, and why |
|---|---|---|
| discover | One broad question per person, one for a rule only they apply, 22 fixed topics, up to 10 follow-ups | gpt-oss-120b: short calls, free |
| mold | Writes the spec. Each rule must quote an answer and code checks the quote; the rest is marked `default` | Gemini 3.8 Flash, then gpt-oss-120b: long input, free. DeepSeek for change orders, which race the shift |
| reading | Adds this client's own intents, claims and fields to the message form | as discover |
| samples | Probes read tools on the practice copy for example data | as discover |
| plan, implement | Seven blind builds in round 1, then up to five repair rounds from hints | DeepSeek (3), MiMo (2), Qwen4 (2): the three best of eight open-weight models in E5 |
| examine | Writes the checks from the spec | gpt-oss-120b: not a builder |
| gate, deploy, release | Code only | none |

When a model is out of quota or slow, the pool moves to the next in the list. A model that times out twice in a row rests for five minutes. Paid calls stop at a fixed cap.

## Checks and gate (`harness/build/gate.py`, `harness/verify/`)

Builders get the spec, the plan, notes on the services and, after a failure, a hint: the rule, the kind of mistake, too high or too low. They never get a check. A builder is a model call without tools, so it has no way to open the folder where the checks are kept. Every verdict is kept (`checks/<product>/<version>/verdict-*.json`).

1. The examiner writes cases: one starting situation, what changes in it, and the calls the rules require.
2. The seven blind builds run every case. What at least three of them, more than half and from two model families, do becomes what the case requires. Unsettled cases keep the examiner's answer.
3. Each build runs in its own process without keys. On top of the cases, every build must never move money before approval, keep the same keys when an event is repeated, ignore instructions in a message, and give the same amount three times.
4. A failed safety or approval check always blocks. A failed rule check blocks unless a second model, asked blind, disagrees with the check or cannot settle it. Even then, a payment or approval that both opinions want and the build never makes still counts.
5. If no round passes, the safe build with the fewest failures is released, and its failures are filed as an issue and counted in the release notes. A finished gate stage is not a passed verdict: Larkspur run 5 released 1.0.0 this way after five saved verdicts that all failed.

After each release the harness plants up to ten bugs in the module and records which ones the checks catch (`mutations.json`). Z3 looks for contradictions in the money rules.

## Deployment, traffic and a live change (`harness/deploy/`)

Each version runs as its own process on its own port, from a folder with the runtime pinned. A delivery goes to the version that is live, and the version that served it is stored with the result.

On a change order the harness amends the spec, builds, gates, starts the new version beside the old one, checks its health and then moves the pointer. From the moment the order arrives, new tickets are held and served by the new version, so none is decided by outdated rules. If the change fails or takes over 15 minutes, the old version serves them. Approval answers are never held: they go to the version that asked. The old version finishes what it started and stops.

## Guard rails

- **Test mode only,** with a spending cap in the model pool.
- **No keys in an app:** it asks the harness to read a message and gets the filled form back.
- **When unsure:** a missing detail is asked for; anything else unclear goes to a person with a note. It never guesses on money.
- **Outages:** calls to the client's world are retried with growing, spread-out waits for about ten minutes. An order that still fails stays open and is taken up again after a restart.

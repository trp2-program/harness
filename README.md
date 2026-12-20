# Delivery harness

Takes a client's request from a first conversation to a released, checked, running app, serves its live traffic, and ships a change while the app is live. Built for the TRP2 Week 2 challenge on Sim Hours (Factory contract v1).

| Read | For |
|---|---|
| [DESIGN.md](DESIGN.md) | how it works and why |
| [RESULTS.md](RESULTS.md) | scores, cost and time, rebuilt from the records |
| [RELEASES.md](RELEASES.md) | every release, its commit and its Sim Hours run |
| [CLAIMS.md](CLAIMS.md) | what we claim, the file behind each claim, and the known gaps |
| [EXPERIMENTS.md](EXPERIMENTS.md), [FAILURES.md](FAILURES.md) | what was tried, what broke, what changed |
| `conversations/`, `ledger/`, `deliveries/`, `checks/` | the records of every run |
| [results/larkspur-run-5.json](results/larkspur-run-5.json) | transcribed official grade for Larkspur run 5, with local counts |
| [results/larkspur-run-5-actions.json](results/larkspur-run-5-actions.json) | local refund, credit and approval actions from that run |

## Where the rubric evidence sits

| Rubric row | Files |
|---|---|
| Discovery and molds | `conversations/`; each product repository holds its mold; `checks/<product>/<version>/RULES.md` maps rules to checks |
| Build and traceability | `harness/repos/`, `RELEASES.md`, `ledger/` |
| Checks and gate | `checks/`, `harness/build/gate.py`, `DESIGN.md` |
| Deployment and traffic | `harness/deploy/`, `deliveries/` |
| Routing and cost | `RESULTS.md`, `ledger/`, `harness/models/models.yaml` |
| Claims | `CLAIMS.md` |

## Start

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
uv sync
make test        # the test suite, no keys needed
cp .env.example .env   # fill in the keys
make serve       # starts the harness and polls the Sim Hours relay
```

- `make rehearse` plays a whole shift against the local stand-in of Sim Hours, with real models (uses the keys in `.env`).
- `make up` runs the same harness in Docker.
- `PYTHONPATH=. uv run python scripts/build_records.py` rebuilds the records, RELEASES.md and RESULTS.md from `state/`, which stays on the machine that ran the harness.

## Coding harness and models

- **Coding harness:** one, `own-loop`: our own loop in `harness/build/`. A build is a model call that returns a whole file. The model has no tools and no file access.
- **Models:** the ordered list per stage is in [`harness/models/models.yaml`](harness/models/models.yaml). DeepSeek V4.1 Flash, MiMo v2.6 Flash and Qwen4 35B-A3B come through OpenRouter; gpt-oss-120b and 20b through Groq; Gemini 3.8 Flash and 4 Hydrogen on Google's free tier. `describe` reports the same list to Sim Hours.

## What is ours and what is not

- **Ours:** everything in `harness/`, `runtime/`, `standin/`, `scripts/` and `tests/`, written for this challenge with Claude Code as the coding assistant.
- **Written by the harness:** the product repositories under [github.com/trp2-program](https://github.com/trp2-program). Their spec, decision module, issues and commits come from the harness's own GitHub App. `runtime/` is copied in unchanged.
- **Libraries:** MCP Python SDK, Starlette, uvicorn, httpx, pydantic, the OpenAI and Anthropic clients, Z3, PyYAML, PyJWT, pytest, ruff, uv. See `pyproject.toml`.
- **Techniques borrowed:** blue-green switching, mutation testing, majority voting over independently written programs, and the Standard Webhooks signature scheme.

`D` numbers in the records (D19, D57) are entries in our decision log, which is kept with the planning notes and not in this repository.

MIT licence.

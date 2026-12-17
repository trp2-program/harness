"""In the sandbox the only models are the ones Sim Hours' gateway offers (Final 2, D58)."""

import logging
import os
import re
from pathlib import Path

import httpx
import yaml

from harness.models.config import DEFAULT_CONFIG, panel_seats, parse_target
from harness.models.pool import ModelPool, Scope, Target
from harness.models.transports import Anthropic, OpenAICompatible

log = logging.getLogger("harness.models")
OPENAI_URL, ANTHROPIC_URL = "SIMHOURS_MODEL_OPENAI_BASE_URL", "SIMHOURS_MODEL_ANTHROPIC_BASE_URL"
# what an unlisted model is counted at, so the budget never treats it as free
UNKNOWN_PRICE = {"input": 1.0, "output": 5.0}


def sandboxed(env=os.environ) -> bool:
    return bool(env.get("SIMHOURS_MODEL_API_KEY") and (env.get(OPENAI_URL) or env.get(ANTHROPIC_URL)))


def from_gateway(
    env=os.environ,
    offered: list[str] | None = None,
    seats: list[str] | None = None,
    path: Path = DEFAULT_CONFIG,
) -> ModelPool:
    cfg = yaml.safe_load(path.read_text())
    wants = cfg["sandbox"]
    key = env["SIMHOURS_MODEL_API_KEY"]
    openai_style = bool(env.get(OPENAI_URL))
    listed = (offered if offered is not None else list_models(env)) or wants["assume"]
    # aliases (~name-latest) and variants (:batch, :free) are other doors to a model already listed
    offered = [m for m in listed if not m.startswith("~") and ":" not in m] or listed
    seats = seats if seats is not None else panel_seats(path)

    def ranked(kind: str, avoid: str = "") -> list[str]:
        chosen = []
        for fragment in wants[kind]:
            chosen += [m for m in offered if fragment in m.lower() and m not in chosen and family(m) != avoid]
        return chosen or [m for m in offered if family(m) != avoid] or offered

    builders = ranked("build")
    build = builders[:3]
    routes = {
        role: ranked(kind, avoid=family(build[0]) if kind == "check" else "")[:3]
        for role, kind in wants["roles"].items()
    }
    # other seats take the next preferred families, so one model family does not settle the vote
    families = list(dict.fromkeys(family(m) for m in builders))
    for n, seat in enumerate(dict.fromkeys(s for s in seats if s != "implement"), 1):
        own = [m for m in builders if len(families) > n and family(m) == families[n]]
        routes[seat] = routes[seat.replace("implement", "plan", 1)] = own[:1] + build
    log.info("gateway offers %d models; builder %s, seats %s", len(offered), build[0],
             [routes[s][0] for s in dict.fromkeys(seats)])  # fmt: skip

    # the effort each model is run at elsewhere, so a reasoning model does not think its answer away
    # a role's own route sets it first: gpt-oss-120b reads at low effort but examines at its default
    by_role = {
        role: {name(t.model): t.effort for t in map(parse_target, ts)} for role, ts in cfg["routes"].items()
    }
    anywhere = {m: e for efforts in by_role.values() for m, e in efforts.items() if e}

    def effort(role: str, model: str) -> str | None:
        own = by_role.get(role, {})
        return own[name(model)] if name(model) in own else anywhere.get(name(model))

    known = {t.split("/", 1)[1]: v for t, v in cfg.get("prices", {}).items()}
    prices = {
        ("gateway", m): next((v for k, v in known.items() if m.endswith(k)), UNKNOWN_PRICE) for m in offered
    }
    ceilings = {m: (v["input"], v["output"]) for (_, m), v in prices.items() if v is not UNKNOWN_PRICE}
    transport = (
        OpenAICompatible("gateway", base_url=env[OPENAI_URL], ceilings=ceilings)
        if openai_style
        else Anthropic(env[ANTHROPIC_URL])
    )
    return ModelPool(
        transports={"gateway": transport},
        scopes=[Scope("gateway", key)],
        routes={role: [Target("gateway", m, effort(role, m)) for m in ms] for role, ms in routes.items()},
        prices=prices,
        cap_usd=float(env.get("SIMHOURS_BUDGET_USD") or 1.0) / 2,
        patience_s=cfg.get("patience_s"),
        timeout_s=cfg.get("timeout_s"),
    )


def name(model: str) -> str:
    return model.rsplit("/", 1)[-1].lower()


def family(model: str) -> str:
    """deepseek for deepseek/deepseek-v4.1-flash and tngtech/deepseek-r1t2-chimera alike."""
    return re.match(r"[a-z]*", name(model)).group() or name(model)


def list_models(env=os.environ) -> list[str]:
    """The gateway's own list; an empty list if it will not say, so roles fall back to the preferences."""
    key = env["SIMHOURS_MODEL_API_KEY"]
    if env.get(OPENAI_URL):
        url, headers = env[OPENAI_URL].rstrip("/") + "/models", {"Authorization": f"Bearer {key}"}
    else:
        url = env[ANTHROPIC_URL].rstrip("/") + "/v1/models"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    for _ in range(3):
        try:
            r = httpx.get(url, headers=headers, timeout=20)
            r.raise_for_status()
            return sorted(m["id"] for m in r.json().get("data", []))
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.warning("the gateway did not list its models: %s", type(e).__name__)
    return []

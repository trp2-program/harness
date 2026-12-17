import logging
import os
from pathlib import Path

import httpx
import yaml

from harness.models.pool import ModelPool, Scope, Target
from harness.models.transports import Anthropic, OpenAICompatible

DEFAULT_CONFIG = Path(__file__).with_name("models.yaml")
log = logging.getLogger("harness.models")

ENV_KEYS = {
    "gemini": "GEMINI_API_KEYS",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEYS",
    "anthropic": "ANTHROPIC_API_KEY",
}


def parse_target(spec: str) -> Target:
    """provider/model, optionally with @effort for how much the model should reason."""
    provider, rest = spec.split("/", 1)
    model, _, effort = rest.partition("@")
    return Target(provider, model, effort or None)


def build_pool(env=os.environ, path: Path = DEFAULT_CONFIG, spent_usd: float = 0.0):
    cfg = yaml.safe_load(path.read_text())
    scopes = [
        Scope(provider, key.strip())
        for provider, var in ENV_KEYS.items()
        for key in env.get(var, "").split(",")
        if key.strip()
    ]

    def by_target(section):
        return {
            (t.provider, t.model): v
            for t, v in ((parse_target(k), v) for k, v in cfg.get(section, {}).items())
        }

    listed = {m: (v["input"], v["output"]) for (p, m), v in by_target("prices").items() if p == "openrouter"}
    transports = {p: OpenAICompatible(p) for p in ("gemini", "groq")} | {
        "openrouter": OpenAICompatible("openrouter", ceilings=listed),
        "anthropic": Anthropic(),
    }

    return ModelPool(
        transports=transports,
        scopes=scopes,
        routes={role: [parse_target(s) for s in specs] for role, specs in cfg["routes"].items()},
        limits=by_target("limits"),
        prices=by_target("prices"),
        spent_usd=max(0.0, spent_usd - cfg.get("cap_counted_from_usd", 0.0)),
        cap_usd=cfg.get("cap_usd", 5.50),
        patience_s=cfg.get("patience_s"),
        timeout_s=cfg.get("timeout_s"),
    )


def panel_seats(path: Path = DEFAULT_CONFIG) -> list[str]:
    """The role each round-1 build is written with (D57)."""
    return yaml.safe_load(path.read_text()).get("panel", [])


def routed_models(path: Path = DEFAULT_CONFIG) -> list[str]:
    routes = yaml.safe_load(path.read_text())["routes"]
    return sorted({parse_target(spec).model for specs in routes.values() for spec in specs})


def openrouter_spent(env=os.environ) -> float:
    """What this OpenRouter key has really spent, so the cap counts earlier runs too."""
    key = env.get(ENV_KEYS["openrouter"], "").split(",")[0].strip()
    if not key:
        return 0.0
    try:
        r = httpx.get(
            "https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"}, timeout=10
        )
        r.raise_for_status()
        spent = float(r.json()["data"].get("usage") or 0)
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.warning("OpenRouter spend not read, the cap counts from zero: %s", type(e).__name__)
        return 0.0
    log.info("OpenRouter has charged $%.2f so far", spent)
    return spent

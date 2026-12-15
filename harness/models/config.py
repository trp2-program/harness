import os
from pathlib import Path

import yaml

from harness.models.pool import ModelPool, Scope, Target
from harness.models.transports import Anthropic, OpenAICompatible

DEFAULT_CONFIG = Path(__file__).with_name("models.yaml")
ENV_KEYS = {
    "gemini": "GEMINI_API_KEYS",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEYS",
    "anthropic": "ANTHROPIC_API_KEY",
}


def _target(spec: str) -> Target:
    provider, model = spec.split("/", 1)
    return Target(provider, model)


def build_pool(env=os.environ, path: Path = DEFAULT_CONFIG, spent_usd: float = 0.0):
    cfg = yaml.safe_load(path.read_text())
    scopes = [
        Scope(provider, key.strip())
        for provider, var in ENV_KEYS.items()
        for key in env.get(var, "").split(",")
        if key.strip()
    ]
    transports = {p: OpenAICompatible(p) for p in ("gemini", "groq", "openrouter")} | {
        "anthropic": Anthropic()
    }

    def by_target(section):
        return {
            (t.provider, t.model): v for t, v in ((_target(k), v) for k, v in cfg.get(section, {}).items())
        }

    return ModelPool(
        transports=transports,
        scopes=scopes,
        routes={role: [_target(s) for s in specs] for role, specs in cfg["routes"].items()},
        limits=by_target("limits"),
        prices=by_target("prices"),
        spent_usd=spent_usd,
        cap_usd=cfg.get("cap_usd", 5.50),
    )


def routed_models(path: Path = DEFAULT_CONFIG) -> list[str]:
    routes = yaml.safe_load(path.read_text())["routes"]
    return sorted({_target(spec).model for specs in routes.values() for spec in specs})

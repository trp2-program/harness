import os
from dataclasses import dataclass, field
from pathlib import Path

from harness.models.config import routed_models


@dataclass(frozen=True)
class Settings:
    signing_secret: str
    state_dir: Path
    workdir: Path
    repo_url: str = "https://github.com/harness-factory/harness"
    harnesses: list[str] = field(default_factory=lambda: ["own-loop"])
    models: list[str] = field(default_factory=routed_models)
    relay_key: str = ""
    work_on_orders: bool = False
    simhours_url: str = "https://simhours.10academy.org"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            signing_secret=os.environ.get("SIMHOURS_SIGNING_SECRET", ""),
            state_dir=Path(os.environ.get("HARNESS_STATE_DIR", "./state")),
            workdir=Path(os.environ.get("HARNESS_WORKDIR", "./work")),
            work_on_orders=True,
            relay_key=os.environ.get("SIMHOURS_RELAY_KEY", ""),
            simhours_url=os.environ.get("SIMHOURS_URL", cls.simhours_url),
            repo_url=os.environ.get("HARNESS_REPO_URL", cls.repo_url),
        )

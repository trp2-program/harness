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
    git_remote: str = ""
    github_org: str = ""
    github_app_id: str = ""
    github_key_path: str = ""
    simhours_url: str = "https://simhours.10academy.org"

    @classmethod
    def from_env(cls) -> "Settings":
        sandbox = os.environ.get("SIMHOURS_WORKDIR")
        return cls(
            signing_secret=os.environ.get("SIMHOURS_SIGNING_SECRET", ""),
            state_dir=Path(sandbox) / "state"
            if sandbox
            else Path(os.environ.get("HARNESS_STATE_DIR", "./state")),
            workdir=Path(sandbox) / "products"
            if sandbox
            else Path(os.environ.get("HARNESS_WORKDIR", "./work")),
            work_on_orders=True,
            git_remote=os.environ.get("SIMHOURS_GIT_REMOTE", ""),
            github_org=os.environ.get("GITHUB_ORG", ""),
            github_app_id=os.environ.get("GITHUB_APP_ID", ""),
            github_key_path=os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH", ""),
            relay_key=os.environ.get("SIMHOURS_RELAY_KEY", ""),
            simhours_url=os.environ.get("SIMHOURS_URL", cls.simhours_url),
            repo_url=os.environ.get("HARNESS_REPO_URL", cls.repo_url),
        )

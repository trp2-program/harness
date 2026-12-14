import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    registration_secret: str
    state_dir: Path
    workdir: Path
    repo_url: str = "https://github.com/harness-factory/harness"
    harnesses: list[str] = field(default_factory=lambda: ["own-loop"])
    models: list[str] = field(
        default_factory=lambda: ["gemini-4-hydrogen", "gemini-3.8-flash", "claude-haiku-5-5"]
    )

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            registration_secret=os.environ.get("SIMHOURS_REGISTRATION_SECRET", ""),
            state_dir=Path(os.environ.get("HARNESS_STATE_DIR", "./state")),
            workdir=Path(os.environ.get("HARNESS_WORKDIR", "./work")),
            repo_url=os.environ.get("HARNESS_REPO_URL", cls.repo_url),
        )

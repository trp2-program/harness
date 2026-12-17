"""One product's repo: a working copy whose every commit names its issue and run (D17)."""

import logging
import re
from pathlib import Path

from harness.repos.git import GitError, git
from harness.repos.homes import HomeError

log = logging.getLogger("harness.repos")
SECRETS = re.compile(
    r"gh[pousr]_\w{20,}|github_pat_\w{20,}|gsk_\w{20,}|AIza[\w-]{30,}|sk-[\w-]{20,}|whsec_[\w+/=]{16,}"
    r"|swrelay\.v1\.\S+|swanpat_\w+|eyJ[\w-]{10,}\.[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY"
)


class SecretFound(Exception):
    pass


class ProductRepo:
    def __init__(self, home, name: str, path: Path, url: str):
        self.home = home
        self.name = name
        self.path = path
        self.url = url
        self.pushed = False

    @classmethod
    async def open(cls, home, name: str, path: Path, description: str) -> "ProductRepo":
        url = await home.create(name, description)
        path.mkdir(parents=True, exist_ok=True)
        if not (path / ".git").exists():
            await git(path, "init", "--quiet", "--initial-branch=main")
        return cls(home, name, path, url)

    async def open_issue(self, title: str, body: str) -> int:
        if self.home.keeps_issues:
            return await self.home.open_issue(self.name, title, body)
        folder = self.path / "issues"
        folder.mkdir(exist_ok=True)
        number = 1 + sum(1 for _ in folder.glob("*.md"))
        (folder / f"{number}.md").write_text(f"# {title}\n\n{body}\n", encoding="utf-8", newline="\n")
        return number

    async def commit(self, subject: str, issue: int | None, run_id: str) -> str:
        """Commit everything in the working copy and push; a failed push is carried by the next one."""
        await git(self.path, "add", "--all")
        if await git(self.path, "status", "--porcelain"):
            await self._refuse_secrets()
            name, email = await self.home.author()
            who = {
                f"GIT_{role}_{k}": v
                for role in ("AUTHOR", "COMMITTER")
                for k, v in (("NAME", name), ("EMAIL", email))
            }
            await git(
                self.path,
                "commit",
                "--quiet",
                "-m",
                f"{subject} ({f'#{issue}, ' if issue else ''}run {run_id})",
                env=who,
            )
        await self.push()
        return await self.head()

    async def push(self) -> bool:
        try:
            remote, access = await self.home.push_access(self.name)
            await git(self.path, "push", "--quiet", remote, "HEAD:refs/heads/main", env=access)
            self.pushed = True
        except (GitError, HomeError) as e:
            self.pushed = False
            log.warning("push of %s failed, the next commit will try again: %s", self.name, e)
        return self.pushed

    async def head(self) -> str:
        return await git(self.path, "rev-parse", "HEAD")

    async def _refuse_secrets(self) -> None:
        added = await git(self.path, "diff", "--cached", "--no-color", "--unified=0")
        if SECRETS.search(added):
            await git(self.path, "reset", "--quiet")
            raise SecretFound(f"{self.name}: a staged file holds something that looks like a key or token")

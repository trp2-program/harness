"""Where product repos live: GitHub under the harness's own App, or a plain git remote (D6, D37)."""

import base64
import time
from datetime import datetime
from pathlib import Path

import httpx
import jwt

from harness.repos.git import git

API = "https://api.github.com"


class HomeError(Exception):
    pass


class GitRemoteHome:
    """A folder or URL that holds bare repos; it has no issues of its own."""

    keeps_issues = False

    def __init__(self, base: str):
        self.is_folder = "://" not in base and "@" not in base
        self.base = Path(base).resolve().as_posix() if self.is_folder else base.rstrip("/")

    async def create(self, name: str, description: str) -> str:
        if self.is_folder:
            bare = Path(self.base) / f"{name}.git"
            if not (bare / "HEAD").exists():
                bare.mkdir(parents=True, exist_ok=True)
                await git(bare, "init", "--quiet", "--bare", "--initial-branch=main")
        return f"{self.base}/{name}.git"

    async def author(self) -> tuple[str, str]:
        return "delivery-harness", "harness@localhost"

    async def push_access(self, name: str) -> tuple[str, dict[str, str]]:
        return f"{self.base}/{name}.git", {}


class GitHubHome:
    """Acts as a GitHub App installation; tokens last an hour and are never written down."""

    keeps_issues = True

    def __init__(self, org: str, app_id: str, key_path: Path, client: httpx.AsyncClient | None = None):
        self.org = org
        self.app_id = app_id
        self.key_path = Path(key_path)
        self._client = client or httpx.AsyncClient(timeout=30)
        self._token, self._expires = "", 0.0
        self._author: tuple[str, str] | None = None

    async def create(self, name: str, description: str) -> str:
        body = {"name": name, "description": description[:300], "private": False, "has_issues": True}
        response = await self._send("POST", f"/orgs/{self.org}/repos", body)
        if response.status_code == 422:
            return (await self._call("GET", f"/repos/{self.org}/{name}"))["html_url"]
        return self._result("POST", f"/orgs/{self.org}/repos", response)["html_url"]

    async def open_issue(self, name: str, title: str, body: str) -> int:
        issue = {"title": title, "body": body}
        return (await self._call("POST", f"/repos/{self.org}/{name}/issues", issue))["number"]

    async def close_issue(self, name: str, number: int) -> None:
        await self._call("PATCH", f"/repos/{self.org}/{name}/issues/{number}", {"state": "closed"})

    async def permissions(self) -> dict[str, str]:
        """What the organisation granted the App."""
        return (await self._call("GET", f"/orgs/{self.org}/installation", as_app=True))["permissions"]

    async def author(self) -> tuple[str, str]:
        if self._author is None:
            login = f"{(await self._call('GET', '/app', as_app=True))['slug']}[bot]"
            user = await self._call("GET", f"/users/{login}")
            self._author = (login, f"{user['id']}+{login}@users.noreply.github.com")
        return self._author

    async def push_access(self, name: str) -> tuple[str, dict[str, str]]:
        basic = base64.b64encode(f"x-access-token:{await self._fresh_token()}".encode()).decode()
        return f"https://github.com/{self.org}/{name}.git", {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
        }

    def forget_token(self) -> None:
        self._token, self._expires = "", 0.0

    async def _fresh_token(self) -> str:
        if time.time() > self._expires - 300:
            installation = await self._call("GET", f"/orgs/{self.org}/installation", as_app=True)
            path = f"/app/installations/{installation['id']}/access_tokens"
            granted = await self._call("POST", path, as_app=True)
            self._token = granted["token"]
            self._expires = datetime.fromisoformat(granted["expires_at"]).timestamp()
        return self._token

    def _app_token(self) -> str:
        now = int(time.time())
        claims = {"iat": now - 60, "exp": now + 540, "iss": self.app_id}
        return jwt.encode(claims, self.key_path.read_bytes(), algorithm="RS256")

    async def _call(self, method: str, path: str, body: dict | None = None, as_app: bool = False) -> dict:
        return self._result(method, path, await self._send(method, path, body, as_app))

    async def _send(self, method, path, body=None, as_app=False) -> httpx.Response:
        credential = self._app_token() if as_app else await self._fresh_token()
        headers = {
            "authorization": f"Bearer {credential}",
            "accept": "application/vnd.github+json",
            "x-github-api-version": "2022-11-28",
        }
        try:
            return await self._client.request(method, API + path, json=body, headers=headers)
        except httpx.TransportError as e:
            raise HomeError(f"GitHub {method} {path}: {type(e).__name__}") from e

    @staticmethod
    def _result(method: str, path: str, response: httpx.Response) -> dict:
        if response.status_code >= 400:
            try:
                reason = response.json().get("message", "")
            except ValueError:
                reason = ""
            raise HomeError(f"GitHub {method} {path}: {response.status_code} {reason}")
        return response.json()

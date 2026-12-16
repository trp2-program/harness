import json
import subprocess
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from harness.repos.homes import GitHubHome, GitRemoteHome, HomeError
from harness.repos.product import ProductRepo


def git(path, *args):
    done = subprocess.run(["git", "-C", str(path), *args], capture_output=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def home(tmp_path):
    return GitRemoteHome(str(tmp_path / "remotes"))


@pytest.fixture
async def repo(home, tmp_path):
    return await ProductRepo.open(home, "halden-1", tmp_path / "work" / "halden-1", "Returns desk")


async def test_a_commit_reaches_the_remote_and_names_its_issue_and_run(repo, tmp_path):
    (repo.path / "mold").mkdir()
    (repo.path / "mold" / "mold.yaml").write_text("rules: []\n")

    sha = await repo.commit("Add the spec", issue=1, run_id="r-1")

    remote = tmp_path / "remotes" / "halden-1.git"
    assert git(remote, "rev-parse", "main") == sha
    assert git(remote, "log", "-1", "--format=%s", "main") == "Add the spec (#1, run r-1)"
    assert git(remote, "show", "main:mold/mold.yaml") == "rules: []"


async def test_commits_are_made_by_the_harness_not_by_the_person_at_the_machine(repo):
    (repo.path / "a.txt").write_text("a")
    await repo.commit("Add a", issue=1, run_id="r-1")

    made_by = git(repo.path, "log", "-1", "--format=%an|%ae|%cn|%ce")
    assert made_by == "delivery-harness|harness@localhost|delivery-harness|harness@localhost"


async def test_nothing_changed_means_no_empty_commit(repo):
    (repo.path / "a.txt").write_text("a")
    first = await repo.commit("Add a", issue=1, run_id="r-1")

    assert await repo.commit("Add a again", issue=1, run_id="r-1") == first


async def test_a_push_that_fails_keeps_the_commit_and_the_next_one_delivers_both(repo, tmp_path):
    remote, away = tmp_path / "remotes" / "halden-1.git", tmp_path / "away.git"
    remote.rename(away)
    (repo.path / "a.txt").write_text("a")
    await repo.commit("Add a", issue=1, run_id="r-1")
    assert repo.pushed is False

    away.rename(remote)
    (repo.path / "b.txt").write_text("b")
    await repo.commit("Add b", issue=1, run_id="r-1")

    assert repo.pushed is True
    assert git(remote, "rev-list", "--count", "main") == "2"


async def test_opening_the_same_product_again_goes_on_where_it_was(repo, home):
    (repo.path / "a.txt").write_text("a")
    sha = await repo.commit("Add a", issue=1, run_id="r-1")

    again = await ProductRepo.open(home, "halden-1", repo.path, "Returns desk")

    assert await again.head() == sha


async def test_a_plain_git_remote_keeps_issues_as_numbered_files(repo):
    first = await repo.open_issue("Build the returns desk", "Order o-1")
    second = await repo.open_issue("Gate failed", "R6 went wrong")

    assert (first, second) == (1, 2)
    assert "Gate failed" in (repo.path / "issues" / "2.md").read_text()


class FakeGitHub:
    """GitHub's App endpoints as documented: JWT for the app, a short-lived token for the rest."""

    def __init__(self, public_key):
        self.public_key = public_key
        self.repos, self.issues, self.tokens = {}, [], 0
        self.valid_for = timedelta(hours=1)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        credential = request.headers["authorization"].removeprefix("Bearer ")
        if path in ("/app", "/orgs/acme/installation") or path.startswith("/app/installations/"):
            claims = jwt.decode(credential, self.public_key, algorithms=["RS256"])
            assert claims["iss"] == "77"
            if path == "/app":
                return httpx.Response(200, json={"slug": "acme-factory"})
            if path == "/orgs/acme/installation":
                return httpx.Response(200, json={"id": 5, "permissions": {"contents": "write"}})
            self.tokens += 1
            expires = (datetime.now(UTC) + self.valid_for).strftime("%Y-%m-%dT%H:%M:%SZ")
            return httpx.Response(201, json={"token": f"ghs_{self.tokens}", "expires_at": expires})
        if credential != f"ghs_{self.tokens}":
            return httpx.Response(401, json={"message": "Bad credentials"})
        body = json.loads(request.content) if request.content else {}
        if path == "/users/acme-factory[bot]":
            return httpx.Response(200, json={"id": 4242})
        if (method, path) == ("POST", "/orgs/acme/repos"):
            if body["name"] in self.repos:
                return httpx.Response(422, json={"message": "name already exists on this account"})
            self.repos[body["name"]] = body
            return httpx.Response(201, json={"html_url": f"https://github.com/acme/{body['name']}"})
        if path.startswith("/repos/acme/") and path.endswith("/issues"):
            self.issues.append(body)
            return httpx.Response(201, json={"number": len(self.issues)})
        if path.startswith("/repos/acme/") and path.split("/")[3] in self.repos:
            return httpx.Response(200, json={"html_url": f"https://github.com{path.removeprefix('/repos')}"})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = tmp_path / "app.pem"
    pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    fake = FakeGitHub(key.public_key())
    home = GitHubHome("acme", "77", pem, client=httpx.AsyncClient(transport=httpx.MockTransport(fake)))
    return home, fake


async def test_the_app_creates_a_public_repo_and_an_issue_as_itself(github):
    home, fake = github

    url = await home.create("halden-1", "Returns desk")
    number = await home.open_issue("halden-1", "Build the returns desk", "Order o-1")

    assert url == "https://github.com/acme/halden-1"
    assert fake.repos["halden-1"]["private"] is False
    assert number == 1
    assert await home.author() == (
        "acme-factory[bot]",
        "4242+acme-factory[bot]@users.noreply.github.com",
    )


async def test_a_repo_that_already_exists_is_used_again(github):
    home, fake = github

    assert await home.create("halden-1", "x") == await home.create("halden-1", "x")


async def test_one_token_is_reused_until_it_is_about_to_expire(github):
    home, fake = github
    await home.create("halden-1", "x")
    await home.open_issue("halden-1", "a", "b")
    assert fake.tokens == 1

    home.forget_token()
    fake.valid_for = timedelta(minutes=2)
    await home.open_issue("halden-1", "a", "b")
    await home.open_issue("halden-1", "a", "b")
    assert fake.tokens == 3


async def test_the_token_goes_to_git_only_through_its_environment(github):
    home, fake = github

    remote, env = await home.push_access("halden-1")

    assert remote == "https://github.com/acme/halden-1.git"
    assert "ghs_" not in remote
    assert any("AUTHORIZATION: basic" in v for v in env.values())


async def test_an_error_from_github_says_what_failed_without_the_token(github):
    home, fake = github

    with pytest.raises(HomeError) as error:
        await home._call("GET", "/repos/acme/missing")

    assert "404" in str(error.value)
    assert "ghs_" not in str(error.value)


async def test_a_file_holding_a_token_is_never_committed(repo, tmp_path):
    from harness.repos.product import SecretFound

    (repo.path / "notes.txt").write_text("factory eyJhbGciOiJIUzI1NiJ9.eyJydW4iOiJyLTEifQ.c2ln")

    with pytest.raises(SecretFound):
        await repo.commit("Add notes", issue=1, run_id="r-1")

    assert git(tmp_path / "remotes" / "halden-1.git", "branch", "--list") == ""


async def test_a_folder_given_relative_to_where_we_run_still_receives_pushes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    repo = await ProductRepo.open(GitRemoteHome("remotes"), "halden-1", tmp_path / "work", "x")
    (repo.path / "a.txt").write_text("a")

    await repo.commit("Add a", issue=1, run_id="r-1")

    assert repo.pushed is True

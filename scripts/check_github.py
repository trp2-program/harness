"""Checks the GitHub App settings without creating anything.

uv run --env-file .env python scripts/check_github.py
"""

import asyncio
import sys
from pathlib import Path

from harness.repos.homes import GitHubHome, HomeError
from harness.settings import Settings

NEEDED = {"administration": "write", "contents": "write", "issues": "write"}

HINTS = {
    "must generate a public key": "This App has no private key on GitHub. On the App's page press "
    "'Generate a private key' and point GITHUB_APP_PRIVATE_KEY_PATH at the file it downloads.",
    "could not be decoded": "The .pem file belongs to another App, or GITHUB_APP_ID is not this App's ID.",
    "Integration not found": "No App has this ID. Copy 'App ID' from the App's page, not the Client ID.",
    "installation: 404": "The App is not installed on this organisation: App page, Install App, your org.",
}


async def main() -> int:
    s = Settings.from_env()
    names = {
        "GITHUB_ORG": s.github_org,
        "GITHUB_APP_ID": s.github_app_id,
        "GITHUB_APP_PRIVATE_KEY_PATH": s.github_key_path,
    }
    if missing := [name for name, value in names.items() if not value]:
        print("Not set in .env:", ", ".join(missing))
        return 1
    if not Path(s.github_key_path).is_file():
        print("No file at GITHUB_APP_PRIVATE_KEY_PATH")
        return 1
    home = GitHubHome(s.github_org, s.github_app_id, Path(s.github_key_path))
    try:
        granted = await home.permissions()
        author, _ = await home.author()
    except (HomeError, ValueError) as e:
        print("GitHub refused:", e)
        for sign, hint in HINTS.items():
            if sign in str(e):
                print("Fix:", hint)
        return 1
    if lacking := [name for name, level in NEEDED.items() if granted.get(name) != level]:
        print("The App still needs read and write on:", ", ".join(lacking))
        return 1
    print(f"Ready: {author} can create repos, commits and issues in {s.github_org}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

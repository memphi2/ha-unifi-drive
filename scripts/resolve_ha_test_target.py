"""Resolve latest stable HA once, with test helpers from the matching Core tag."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
from urllib.request import Request, urlopen


def _read_json(url: str, *, token: str = "") -> dict:
    """Read metadata from the fixed HTTPS endpoints used by this resolver."""
    headers = {"Accept": "application/json", "User-Agent": "unas-ci"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    # URLs below use fixed HTTPS hosts and validated version components only.
    with urlopen(request, timeout=30) as response:  # nosec B310
        data = json.load(response)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON metadata object")
    return data


def resolve_target(target: str, *, token: str = "") -> tuple[str, str]:
    """Keep the minimum pinned; resolve latest without prerelease fallback."""
    latest = target == "latest"
    if latest:
        target = _read_json("https://pypi.org/pypi/homeassistant/json")["info"]["version"]
    if not isinstance(target, str) or not re.fullmatch(r"\d{4}\.\d{1,2}\.\d+", target):
        raise ValueError("Expected a stable Home Assistant version")
    if not latest:
        return target, ""
    commit = _read_json(
        f"https://api.github.com/repos/home-assistant/core/commits/{target}",
        token=token,
    )["sha"]
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Expected an immutable Core commit SHA")
    return target, commit


def main() -> None:
    """Publish the exact version and helper commit as GitHub step outputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="latest or the pinned minimum HA version")
    args = parser.parse_args()
    version, commit = resolve_target(args.target, token=os.environ.get("GH_TOKEN", ""))
    output = f"version={version}\nhelper_commit={commit}\n"
    print(output, end="")
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(output)


if __name__ == "__main__":
    main()

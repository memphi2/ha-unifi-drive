"""Verify publication checks against disposable repositories and synthetic data."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.repo_hygiene import has_private_email


@pytest.mark.parametrize("where", ["author", "message", "tag", "deleted", "path", "bot", "signoff"])
def test_git_privacy(tmp_path, where):
    checker = Path(__file__).resolve().parents[1] / "scripts/check_git_privacy.py"
    alias = "123+tester" + "@users.noreply.github.com"
    address = "private" + "@example.invalid"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_EMAIL=alias, GIT_COMMITTER_EMAIL=alias,
               GIT_AUTHOR_NAME="Tester", GIT_COMMITTER_NAME="Tester")

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, env=env, check=True, capture_output=True)

    def scan():
        return subprocess.run([sys.executable, str(checker)], cwd=tmp_path,
                              env=env, text=True, capture_output=True)

    git("init", "-b", "main")
    git("commit", "--allow-empty", "-m", "Initial")
    assert scan().returncode == 0
    if where in {"bot", "signoff"}:
        signoff = "Signed-off-by: dependabot[bot] <support" + "@github.com>"
        if where == "bot":
            env["GIT_AUTHOR_NAME"] = "dependabot[bot]"
            env["GIT_AUTHOR_EMAIL"] = "49699333+dependabot[bot]" + "@users.noreply.github.com"
            git("commit", "--allow-empty", "-m", "Update", "-m", signoff)
            assert scan().returncode == 0
            git("commit", "--allow-empty", "-m", address, "-m", signoff)
        else:
            git("commit", "--allow-empty", "-m", "Update", "-m", signoff)
    elif where == "tag":
        git("tag", "-a", "v1", "-m", address)
    elif where == "author":
        env["GIT_AUTHOR_EMAIL"] = address
        git("commit", "--allow-empty", "-m", "Update")
    elif where == "message":
        git("commit", "--allow-empty", "-m", f"Co-authored-by: Tester <{address}>")
    else:
        path = tmp_path / (address if where == "path" else "note")
        path.write_text(address if where == "deleted" else "test")
        git("add", ".")
        git("commit", "-m", "Add")
        git("rm", path.name)
        git("commit", "-m", "Remove")
    result = scan()
    assert result.returncode != 0
    assert "Non-noreply email" in result.stderr
    assert address not in result.stderr + result.stdout


def test_email_encodings():
    assert has_private_email(b"person" + b"%40example.invalid")
    assert has_private_email(("person" + "@example.invalid").encode("utf-16"))
    assert not has_private_email(b"noreply@github.com")

#!/usr/bin/env python3
"""Validate release ZIP layout, privacy and legal hygiene."""

from __future__ import annotations

from pathlib import Path
import sys
from zipfile import BadZipFile, ZipFile


SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from repo_hygiene import (  # noqa: E402
    fail,
    file_hygiene_issues,
    ok,
    zip_files,
)


EXPECTED_ROOT = "unifi_unas/"
REQUIRED_MEMBERS = (
    "unifi_unas/__init__.py",
    "unifi_unas/manifest.json",
    "unifi_unas/LICENSE",
)


def _release_zip_issues(zip_path: Path) -> list[str]:
    """Return release ZIP privacy, legal and layout issues."""
    issues: list[str] = []
    if not zip_path.exists():
        return ["missing release ZIP"]
    if zip_path.is_dir():
        return ["release ZIP path is a directory"]

    try:
        with ZipFile(zip_path) as archive:
            names = {name.replace("\\", "/") for name in archive.namelist()}
            if not names:
                return ["release ZIP is empty"]

            for required in REQUIRED_MEMBERS:
                if required not in names:
                    issues.append(f"missing required member: {required}")

            for member, data in zip_files(archive, issues, expected_root=EXPECTED_ROOT):
                if member == "unifi_unas/LICENSE" and data != (
                    SCRIPTS_DIR.parent / "LICENSE"
                ).read_bytes():
                    issues.append("release LICENSE differs from the repository license")
                issues.extend(file_hygiene_issues(member, data))
    except BadZipFile:
        return ["invalid ZIP file"]

    return issues


def check_release_zip(zip_path: Path) -> None:
    """Fail if the release ZIP is unsafe for publication."""
    issues = _release_zip_issues(zip_path)
    if issues:
        fail("release ZIP privacy/legal/layout scan failed:\n" + "\n".join(issues))
    ok("Release ZIP privacy, legal and layout scan passed")


def main(argv: list[str] | None = None) -> None:
    """Run the release ZIP check."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        fail("Usage: scripts/check_release_zip.py <release-zip>")
    check_release_zip(Path(args[0]))


if __name__ == "__main__":
    main()

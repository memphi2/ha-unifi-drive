"""Check all fetched Git objects reachable from refs, without echoing private data."""

import re
import shutil
import subprocess  # nosec B404
import sys
from tempfile import TemporaryFile

from repo_hygiene import GITHUB_ALIAS, has_private_email


def _normalize_dependabot(data: bytes) -> bytes:
    """Recognize only Dependabot's public Git author and exact sign-off."""
    header, separator, message = data.partition(b"\n\n")
    author = b"author dependabot[bot] <49699333+dependabot[bot]" + b"@users.noreply.github.com>"
    if not any(line.startswith(author + b" ") for line in header.splitlines()):
        return data
    header = header.replace(author, b"author dependabot[bot] <noreply@github.com>", 1)
    signoff = b"Signed-off-by: dependabot[bot] <support" + b"@github.com>"
    return header + separator + b"\n".join(line for line in message.split(b"\n") if line != signoff)


def audit() -> None:
    git = shutil.which("git")
    if not git:
        raise RuntimeError
    command = [git, "--no-replace-objects"]

    def read(*args: str) -> bytes:
        return subprocess.check_output(  # nosec B603
            [*command, *args], stderr=subprocess.DEVNULL
        )

    if read("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise RuntimeError
    if has_private_email(read("for-each-ref", "--format=%(refname)")):
        raise SystemExit("Non-noreply email in ref name")
    with TemporaryFile() as queue:
        queue.write(read("rev-list", "--objects", "--no-object-names", "--all", "HEAD"))
        queue.seek(0)
        with subprocess.Popen(  # nosec B603
            [*command, "cat-file", "--batch"], stdin=queue,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as process:
            stream = process.stdout
            if stream is None:
                raise RuntimeError
            for header in stream:
                oid, kind, length = header.split()
                size = int(length)
                if size > 25 * 1024 * 1024:
                    raise RuntimeError
                data = stream.read(size)
                if len(data) != size or stream.read(1) != b"\n":
                    raise RuntimeError
                if kind == b"commit":
                    data = _normalize_dependabot(data)
                invalid = has_private_email(data)
                if kind in (b"tag", b"commit"):
                    identities = re.findall(
                        rb"^(?:author|committer|tagger) .*?<(.*?)>",
                        data.partition(b"\n\n")[0], re.M,
                    )
                    invalid |= any(not GITHUB_ALIAS.fullmatch(i) for i in identities)
                if invalid:
                    raise SystemExit(f"Non-noreply email in {kind.decode()} {oid[:12].decode()}")
            if process.wait():
                raise RuntimeError


if __name__ == "__main__":
    try:
        audit()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        sys.exit("Git privacy verification incomplete; use a full checkout")
    print("Git identity and email audit passed")

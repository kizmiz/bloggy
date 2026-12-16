#!/usr/bin/env python3
"""Pre-commit guard: refuse staged .env files, private keys and obvious secret literals."""

from __future__ import annotations

import re
import subprocess
import sys

BLOCKED_NAMES = re.compile(
    r"(^|/)(\.env(\..+)?|secrets\.json|.*\.(pem|key|p12|pfx|keystore))$"
)
ALLOWED = {".env.example"}
SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{30,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]
BINARY_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".mp3", ".woff", ".woff2")


def staged_files() -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line.strip()]


def main() -> int:
    problems: list[str] = []
    for name in staged_files():
        base = name.rsplit("/", 1)[-1]
        if name in ALLOWED or base in ALLOWED:
            continue
        if BLOCKED_NAMES.search(name):
            problems.append(f"{name}: secret-bearing file must not be committed")
            continue
        if name.endswith(BINARY_SUFFIXES):
            continue
        try:
            text = subprocess.run(
                ["git", "show", f":{name}"], capture_output=True, text=True, check=False
            ).stdout
        except OSError:
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                problems.append(f"{name}: looks like a real secret ({pattern.pattern})")
                break
    if problems:
        print("Secret check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

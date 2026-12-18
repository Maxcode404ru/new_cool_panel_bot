#!/usr/bin/env python3
"""Publish one locally built candidate image under an immutable GHCR tag.

Validates the allowlisted repository and tag, refuses to rewrite an existing
remote tag, pushes, and prints the resolved `sha256:` digest on stdout.

Usage:
  publish_image.py --source ghcr.io/mxlxtxff/ttxvpn-backend:candidate \
    --ref ghcr.io/mxlxtxff/ttxvpn-backend --tag git-<64hex>[-r<attempt>]

Exit codes: 0 published, 2 refused.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

ALLOWED_REPOSITORIES = {
    "ghcr.io/mxlxtxff/ttxvpn-backend",
    "ghcr.io/mxlxtxff/ttxvpn-bot",
    "ghcr.io/mxlxtxff/ttxvpn-frontend",
    "ghcr.io/mxlxtxff/ttxvpn-database",
    "ghcr.io/mxlxtxff/ttxvpn-pgbackrest",
}
TAG_RE = re.compile(r"^git-[0-9a-f]{64}(-dev)?(-r[0-9]+)?$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
FRONTEND = "ghcr.io/mxlxtxff/ttxvpn-frontend"
# `denied` also means the private manifest is not visible, i.e. the tag does
# not exist for this authenticated writer; a timeout must not be treated so.
ABSENT_MARKERS = ("not found", "denied", "manifest unknown")


class PublishError(RuntimeError):
    pass


def validate(ref: str, tag: str) -> None:
    if ref not in ALLOWED_REPOSITORIES:
        raise PublishError("repository is not an allowlisted GHCR package")
    if not TAG_RE.match(tag):
        raise PublishError("tag is not an immutable git-<64hex> tag")
    if (ref == FRONTEND) != ("-dev" in tag):
        raise PublishError("only the frontend DEV flavor carries -dev")


def remote_tag_absent(ref: str, tag: str, run=subprocess.run) -> bool:
    result = run(
        ["docker", "buildx", "imagetools", "inspect", f"{ref}:{tag}"],
        check=False, capture_output=True, text=True,
    )
    if result.returncode == 0:
        return False
    message = (result.stdout + result.stderr).lower()
    if not any(marker in message for marker in ABSENT_MARKERS):
        raise PublishError("cannot prove the remote tag is absent; refusing to push")
    return True


def publish(source: str, ref: str, tag: str, runner=subprocess.run) -> str:
    validate(ref, tag)
    target = f"{ref}:{tag}"
    if not remote_tag_absent(ref, tag, run=runner):
        raise PublishError("immutable tag already exists; refusing to rewrite it")
    runner(["docker", "tag", source, target], check=True)
    # Progress must not reach stdout: the caller captures stdout as the digest.
    runner(["docker", "push", target], check=True, stdout=sys.stderr, stderr=sys.stderr)
    output = runner(
        ["docker", "inspect", "--format", "{{range .RepoDigests}}{{println .}}{{end}}", target],
        check=True, capture_output=True, text=True,
    ).stdout
    digests = {
        line.split("@", 1)[1]
        for line in output.splitlines()
        if line.startswith(ref + "@") and DIGEST_RE.match(line.split("@", 1)[1])
    }
    if len(digests) != 1:
        raise PublishError("pushed image does not resolve to exactly one digest")
    return digests.pop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish an immutable GHCR candidate")
    parser.add_argument("--source", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args(argv)
    try:
        digest = publish(args.source, args.ref, args.tag)
    except (PublishError, subprocess.CalledProcessError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

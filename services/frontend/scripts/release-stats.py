#!/usr/bin/env python3
"""Report endpoint Git text-line changes for an immutable release range."""
import json
import subprocess
import sys
from pathlib import PurePosixPath


def git(*args):
    return subprocess.check_output(["git", *args])


def category(path):
    parts = PurePosixPath(path).parts
    if any(p in {"node_modules", ".next", "public", "vendor", "generated"} for p in parts):
        return None
    if not path.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs", ".css", ".py", ".sh")):
        return None
    if ".test." in path or ".spec." in path or "tests" in parts:
        return "tests"
    if "migrations" in parts:
        return "migrations"
    if parts[0] == "scripts":
        return "scripts"
    return "application"


def report(base_ref, target_ref):
    base = git("rev-parse", "--verify", f"{base_ref}^{{commit}}").decode().strip()
    target = git("rev-parse", "--verify", f"{target_ref}^{{commit}}").decode().strip()
    subprocess.run(["git", "merge-base", "--is-ancestor", base, target], check=True)
    totals = {k: {"added": 0, "deleted": 0} for k in ["application", "tests", "scripts", "migrations", "source", "all_text"]}
    fields = iter(git("diff", "--numstat", "-z", "--find-renames", base, target).split(b"\0"))
    binary = 0
    for field in fields:
        if not field:
            continue
        added, deleted, path = field.split(b"\t", 2)
        if path:
            old_path = new_path = path.decode("utf-8", "surrogateescape")
        else:
            old_path = next(fields).decode("utf-8", "surrogateescape")
            new_path = next(fields).decode("utf-8", "surrogateescape")
        if added == b"-" or deleted == b"-":
            binary += 1
            continue
        for key, value, name in [("added", int(added), new_path), ("deleted", int(deleted), old_path)]:
            totals["all_text"][key] += value
            group = category(name)
            if group:
                totals[group][key] += value
                totals["source"][key] += value
    return {"base_sha": base, "target_sha": target,
            "commits": int(git("rev-list", "--count", f"{base}..{target}")),
            "lines": totals, "binary_files": binary}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: python3 scripts/release-stats.py BASE_TAG_OR_SHA TARGET_TAG_OR_SHA")
    print(json.dumps(report(*sys.argv[1:]), indent=2))

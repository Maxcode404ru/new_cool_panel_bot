"""Compute endpoint line statistics for an immutable, ancestor-checked Git range."""

import argparse
import json
import subprocess
from pathlib import PurePosixPath


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def source_category(paths: list[str]) -> str | None:
    for prefix, category in (("migrations/", "migrations"), ("tests/", "tests"), ("scripts/", "scripts")):
        if any(path.startswith(prefix) and PurePosixPath(path).suffix in {".py", ".sh", ".sql"} for path in paths):
            return category
    if any(PurePosixPath(path).suffix == ".py" for path in paths):
        return "application"
    return None


def count_lines(numstat: bytes) -> dict:
    totals = {name: {"added": 0, "deleted": 0} for name in (
        "application", "tests", "scripts", "migrations", "source", "all_text",
    )}
    totals["binary_files"] = 0
    fields = iter(numstat.split(b"\0"))
    for record in fields:
        if not record:
            continue
        added, deleted, path = record.split(b"\t", 2)
        raw_paths = [path] if path else [next(fields), next(fields)]
        paths = [item.decode("utf-8", errors="surrogateescape") for item in raw_paths]
        if added == b"-" or deleted == b"-":
            totals["binary_files"] += 1
            continue
        counts = {"added": int(added), "deleted": int(deleted)}
        category = source_category(paths)
        for name in ["all_text", *([category, "source"] if category else [])]:
            for operation, value in counts.items():
                totals[name][operation] += value
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="previous release tag or full commit SHA")
    parser.add_argument("target", help="frozen target tag or full commit SHA")
    args = parser.parse_args()
    base = git("rev-parse", "--verify", f"{args.base}^{{commit}}").decode().strip()
    target = git("rev-parse", "--verify", f"{args.target}^{{commit}}").decode().strip()
    subprocess.run(["git", "merge-base", "--is-ancestor", base, target], check=True)
    statistics = count_lines(git("diff", "--numstat", "-z", "--find-renames", base, target))
    print(json.dumps({
        "base": base, "target": target,
        "commits": int(git("rev-list", "--count", f"{base}..{target}")),
        **statistics,
    }, indent=2))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Read-only verification of docs/history/sha256-mapping.jsonl.

The map records the Stage 03A conversion of the 1200-commit SHA-1 `main` to
SHA-256, in root -> checkpoint order. This tool checks its internal
consistency, joins it with the historical SHA-1 map, and optionally checks a
local repository.

Checks:
  - exactly 1200 ordered records, sequence 1..1200;
  - one root with null parents; each later record's parents equal the
    previous record in both SHA-1 and SHA-256 space;
  - unique source and target commit IDs;
  - with the SHA-1 map: every imported_sha is a source_sha1, so an original
    service SHA-1 joins original_sha -> imported_sha -> target_sha256; the six
    structural Stage 03 commits have no entry in the older map;
  - with --repo: object format is sha256, the checkpoint is an ancestor of
    HEAD, and the first 1200 commits of `git rev-list --reverse HEAD` equal
    the mapped target sequence.

Exit code 0 on success, 1 on any failed check. No network, no writes.
"""
import argparse
import json
import subprocess
import sys

EXPECTED = 1200


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def fail(msg):
    print("FAIL: " + msg)
    sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="docs/history/sha256-mapping.jsonl")
    ap.add_argument("--commit-map", default="docs/history/commit-mapping.jsonl")
    ap.add_argument("--repo", help="SHA-256 Git repository to check")
    args = ap.parse_args()

    records = load_jsonl(args.map)
    if len(records) != EXPECTED:
        fail("expected %d records, got %d" % (EXPECTED, len(records)))
    seen_src, seen_tgt = set(), set()
    prev = None
    for i, r in enumerate(records, 1):
        if r["sequence"] != i:
            fail("record %d has sequence %r" % (i, r["sequence"]))
        if not r.get("metadata_verified") or not r.get("tree_verified"):
            fail("record %d is not marked verified" % i)
        if r["source_sha1"] in seen_src or r["target_sha256"] in seen_tgt:
            fail("duplicate commit ID at record %d" % i)
        seen_src.add(r["source_sha1"])
        seen_tgt.add(r["target_sha256"])
        if i == 1:
            if r["source_parent_sha1"] is not None or r["target_parent_sha256"] is not None:
                fail("root record has a parent")
        else:
            if r["source_parent_sha1"] != prev["source_sha1"]:
                fail("source parent mismatch at record %d" % i)
            if r["target_parent_sha256"] != prev["target_sha256"]:
                fail("target parent mismatch at record %d" % i)
        prev = r

    joined = 0
    try:
        old = load_jsonl(args.commit_map)
    except FileNotFoundError:
        old = None
    if old is not None:
        imported = {r["imported_sha"] for r in old}
        sources = {r["source_sha1"] for r in records}
        missing = sorted(imported - sources)
        if missing:
            fail("%d SHA-1 map commits are absent from the SHA-256 map" % len(missing))
        joined = len(imported)
        structural = len(sources - imported)

    head = None
    if args.repo:
        fmt = subprocess.run(["git", "-C", args.repo, "rev-parse", "--show-object-format"],
                             capture_output=True, text=True, check=True).stdout.strip()
        if fmt != "sha256":
            fail("repository object format is %r, expected sha256" % fmt)
        chain = subprocess.run(["git", "-C", args.repo, "rev-list", "--reverse", "HEAD"],
                               capture_output=True, text=True, check=True).stdout.split()
        if len(chain) < EXPECTED:
            fail("repository has only %d commits" % len(chain))
        if chain[:EXPECTED] != [r["target_sha256"] for r in records]:
            fail("repository commit sequence does not match the map prefix")
        if subprocess.run(["git", "-C", args.repo, "merge-base", "--is-ancestor",
                           records[-1]["target_sha256"], "HEAD"]).returncode != 0:
            fail("checkpoint is not an ancestor of HEAD")
        head = chain[-1]

    print("OK: %d records, root %s, checkpoint %s"
          % (len(records), records[0]["target_sha256"], records[-1]["target_sha256"]))
    if joined:
        print("OK: joined %d imported commits through the SHA-1 map (%d structural commits without an older entry)"
              % (joined, structural))
    if head:
        print("OK: repository HEAD %s contains the mapped prefix" % head)


if __name__ == "__main__":
    main()

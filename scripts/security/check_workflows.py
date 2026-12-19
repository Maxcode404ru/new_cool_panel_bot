#!/usr/bin/env python3
"""Static supply-chain and permission checks for GitHub Actions workflows.

Rules enforced on every `.github/workflows/*.yml`:
  - top-level `permissions: {}` and explicit minimal job permissions;
  - only `packages: write` (publish job) may appear as a write scope;
  - every `uses:` is pinned to a full 40-hex action commit, a `docker://`
    digest, or a local `./` action;
  - no `pull_request_target`, `workflow_run` trigger or `write-all`;
  - no untrusted GitHub expression interpolated into a `run:` script;
  - no `continue-on-error`, no self-hosted runner;
  - a `concurrency` group exists;
  - every checkout step disables persisted credentials;
  - CI stays CI-only: no deploy/deployment job, deployment environment, remote
    execution or SSH/deploy action, deploy CLI invocation, or SSH/deploy secret
    may be added back to the workflow.

Exit codes: 0 clean, 2 violations.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

PINNED_ACTION = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?@[0-9a-f]{40}$")
DOCKER_DIGEST = re.compile(r"^docker://[^@]+@sha256:[0-9a-f]{64}$")
ALLOWED_WRITE_SCOPES = {"packages"}
FORBIDDEN_UNTRUSTED = ("github.event", "github.head_ref", "secrets.", "inputs.")
PUBLISH_JOB = "images"
FORBIDDEN_DEPLOY_MARKERS = (
    "ssh_entry",
    "ssh_runner",
    "ssh_protocol",
    "DEV_SSH_",
    "TTXVPN_DEV_DEPLOY_ENABLED",
    "ttxvpn-dev-deploy",
)
DEPLOY_CLI_RE = re.compile(r"(?<![A-Za-z0-9_])deploy\.py\b|\bscripts\.deployment\.deploy\b")
REMOTE_COMMAND_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:ssh|scp|sftp|sshpass|ssh-keyscan|mosh)(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
ACTION_DEPLOY_RE = re.compile(
    r"(?:^|[/_-])(?:ssh|scp|sftp|sshpass|ssh-keyscan|mosh|deploy)(?:[/_-]|$)",
    re.IGNORECASE,
)
SECRET_NAME_RE = re.compile(r"(?:^|[_-])(?:SSH|DEPLOY)(?:[_-]|$)", re.IGNORECASE)
REF_EXPR_RE = re.compile(r"(?:secrets|vars)(?:\s*\.\s*|\s*\[\s*['\"])([A-Za-z0-9_]+)")


def walk_steps(workflow: dict):
    for job_name, job in (workflow.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            yield job_name, job, step


def _has_secrets(value: object) -> bool:
    return re.search(r"secrets(?:\.|\[)", str(value or "")) is not None


def _push_main_gated(job: dict) -> bool:
    condition = str(job.get("if") or "")
    required = ("github.event_name == 'push'", "github.ref == 'refs/heads/main'")
    return "||" not in condition and all(part in condition for part in required)


def _deploy_text_problems(name: str, job_name: str, text: str) -> list[str]:
    problems: list[str] = []
    if DEPLOY_CLI_RE.search(text):
        problems.append(
            f"{name}:{job_name}: deploy CLI invocation is forbidden in CI"
        )
    if REMOTE_COMMAND_RE.search(text):
        problems.append(
            f"{name}:{job_name}: remote execution via SSH is forbidden in CI"
        )
    for secret_name in REF_EXPR_RE.findall(text):
        if SECRET_NAME_RE.search(secret_name):
            problems.append(
                f"{name}:{job_name}: deploy/SSH reference {secret_name} is forbidden in CI"
            )
    return problems


def check_workflow(workflow: dict, name: str) -> list[str]:
    problems: list[str] = []
    triggers = workflow.get("on", workflow.get(True))
    trigger_names = set(triggers) if isinstance(triggers, (dict, list)) else {triggers}
    if "pull_request_target" in trigger_names:
        problems.append(f"{name}: pull_request_target is forbidden")
    if "workflow_run" in trigger_names:
        problems.append(f"{name}: workflow_run is forbidden")
    concurrency = workflow.get("concurrency")
    if not concurrency:
        problems.append(f"{name}: no concurrency group")
    elif isinstance(concurrency, dict) and concurrency.get("cancel-in-progress") is True:
        problems.append(
            f"{name}: top-level cancel-in-progress true would cancel active work"
        )

    permissions = workflow.get("permissions")
    if permissions != {}:
        problems.append(f"{name}: top-level permissions must be exactly {{}}")

    workflow_env = workflow.get("env") or {}
    if any(_has_secrets(value) for value in workflow_env.values()):
        problems.append(f"{name}: secrets are forbidden in top-level env; use a gated step env")
    for key, value in workflow_env.items():
        if SECRET_NAME_RE.search(str(key)):
            problems.append(
                f"{name}:workflow: deploy/SSH environment variable {key} is forbidden in CI"
            )
        if isinstance(value, str):
            problems.extend(_deploy_text_problems(name, "workflow", value))
    for job_name, job in (workflow.get("jobs") or {}).items():
        if job.get("continue-on-error"):
            problems.append(f"{name}:{job_name}: continue-on-error is forbidden")
        runs_on = job.get("runs-on")
        if "self-hosted" in str(runs_on):
            problems.append(f"{name}:{job_name}: self-hosted runners are forbidden")
        if any(_has_secrets(value) for value in (job.get("env") or {}).values()):
            problems.append(f"{name}:{job_name}: secrets forbidden in job env; use step env")
        job_name_text = str(job_name or "").lower()
        display_name = str(job.get("name") or "").lower()
        if "deploy" in job_name_text or "deploy" in display_name:
            problems.append(
                f"{name}:{job_name}: deploy jobs are forbidden in the CI-only workflow"
            )
        if job.get("environment") is not None:
            problems.append(
                f"{name}:{job_name}: deployment environments are forbidden in the CI-only workflow"
            )
        for key, value in (job.get("env") or {}).items():
            if SECRET_NAME_RE.search(str(key)):
                problems.append(
                    f"{name}:{job_name}: deploy/SSH environment variable {key} is forbidden in CI"
                )
            if isinstance(value, str):
                problems.extend(_deploy_text_problems(name, job_name, value))
        if isinstance(job.get("if"), str):
            problems.extend(_deploy_text_problems(name, job_name, job["if"]))
        job_blob = repr(job)
        for marker in FORBIDDEN_DEPLOY_MARKERS:
            if marker in job_blob:
                problems.append(
                    f"{name}:{job_name}: server deploy reference {marker} is forbidden in CI"
                )
        for step in job.get("steps") or []:
            for key in (step.get("env") or {}).keys():
                if SECRET_NAME_RE.search(str(key)):
                    problems.append(
                        f"{name}:{job_name}: deploy/SSH environment variable {key} is forbidden in CI"
                    )
            for key in (step.get("with") or {}).keys():
                if SECRET_NAME_RE.search(str(key)):
                    problems.append(
                        f"{name}:{job_name}: deploy/SSH input {key} is forbidden in CI"
                    )
            strings = []
            for value in (step.get("run"), step.get("if"), step.get("name"),
                          *(step.get("env") or {}).values(),
                          *(step.get("with") or {}).values()):
                if isinstance(value, str):
                    strings.append(value)
            for text in strings:
                problems.extend(_deploy_text_problems(name, job_name, text))
            uses = step.get("uses")
            if isinstance(uses, str):
                action_repo = uses.split("@", 1)[0]
                if ACTION_DEPLOY_RE.search(action_repo):
                    problems.append(
                        f"{name}:{job_name}: deploy/SSH action is forbidden in CI: {action_repo}"
                    )
        job_permissions = job.get("permissions")
        if job_permissions is not None:
            if not isinstance(job_permissions, dict):
                problems.append(f"{name}:{job_name}: permissions must be a mapping")
            else:
                for scope, value in job_permissions.items():
                    if value == "write" and scope not in ALLOWED_WRITE_SCOPES:
                        problems.append(f"{name}:{job_name}: write scope {scope} is not allowed")
                    if value == "write" and job_name != PUBLISH_JOB:
                        problems.append(
                            f"{name}:{job_name}: only {PUBLISH_JOB} may request write"
                        )
                    if value == "write" and scope == "packages":
                        condition = str(job.get("if") or "")
                        required = ("github.event_name == 'push'",
                                    "github.ref == 'refs/heads/main'")
                        if ("||" in condition
                                or any(part not in condition for part in required)):
                            problems.append(
                                f"{name}:{job_name}: packages write must be gated "
                                "by push AND main (no alternative path)"
                            )
                    if value not in ("read", "write", "none"):
                        problems.append(f"{name}:{job_name}: invalid permission {scope}")

    for job_name, job, step in walk_steps(workflow):
        tainted = {
            key for key, value in {**workflow_env, **(job.get("env") or {})}.items()
            if isinstance(value, str)
            and any(marker in value for marker in FORBIDDEN_UNTRUSTED)
        }
        tainted |= {
            key for key, value in (step.get("env") or {}).items()
            if isinstance(value, str)
            and any(marker in value for marker in FORBIDDEN_UNTRUSTED)
        }
        if step.get("continue-on-error"):
            problems.append(f"{name}:{job_name}: step continue-on-error is forbidden")
        step_env = step.get("env") or {}
        step_with = step.get("with") or {}
        if any(_has_secrets(value) for value in (*step_env.values(), *step_with.values())):
            if not _push_main_gated(job):
                problems.append(
                    f"{name}:{job_name}: secrets in step env/with require a push AND main job gate"
                )
        uses = step.get("uses")
        if uses:
            if not (PINNED_ACTION.match(uses) or DOCKER_DIGEST.match(uses)
                    or uses.startswith("./")):
                problems.append(f"{name}:{job_name}: action is not pinned to a commit: {uses}")
        run_script = step.get("run")
        if isinstance(run_script, str):
            for marker in FORBIDDEN_UNTRUSTED:
                if marker in run_script:
                    problems.append(
                        f"{name}:{job_name}: untrusted expression {marker} in run"
                    )
            for variable in tainted:
                if re.search(rf"\$\{{?{variable}\b", run_script):
                    problems.append(
                        f"{name}:{job_name}: tainted env {variable} used in run"
                    )
        with_args = step.get("with") or {}
        if uses and uses.startswith("actions/checkout"):
            if with_args.get("persist-credentials") is not False:
                problems.append(
                    f"{name}:{job_name}: checkout must set persist-credentials: false"
                )
    return problems


def check_directory(directory: Path) -> list[str]:
    workflows = sorted(directory.glob("*.yml")) + sorted(directory.glob("*.yaml"))
    if not workflows:
        return [f"{directory}: no workflow files"]
    problems: list[str] = []
    for path in workflows:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(workflow, dict):
            problems.append(f"{path.name}: workflow is not a mapping")
            continue
        problems.extend(check_workflow(workflow, path.name))
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Workflow permission/pinning checks")
    parser.add_argument("--directory", default=".github/workflows")
    args = parser.parse_args(argv)
    problems = check_directory(Path(args.directory))
    for problem in problems:
        print(problem)
    return 0 if not problems else 2


if __name__ == "__main__":
    raise SystemExit(main())

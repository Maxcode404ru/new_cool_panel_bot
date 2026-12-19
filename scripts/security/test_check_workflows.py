#!/usr/bin/env python3
"""Tests for check_workflows.py with synthetic workflow documents.

Run with: python3 scripts/security/test_check_workflows.py
"""

from __future__ import annotations

import copy
import importlib.util
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("check_workflows", HERE / "check_workflows.py")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules["check_workflows"] = MODULE
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"


def workflow() -> dict:
    document = {
        "name": "ci",
        "on": {"push": {"branches": ["main"]}, "pull_request": {}},
        "concurrency": {"group": "ci-${{ github.ref }}"},
        "permissions": {},
        "jobs": {
            "verify": {
                "runs-on": "ubuntu-latest",
                "permissions": {"contents": "read"},
                "steps": [
                    {"uses": CHECKOUT, "with": {"persist-credentials": False}},
                    {"run": "python3 scripts/check.py"},
                ],
            },
            "images": {
                "runs-on": "ubuntu-latest",
                "if": "github.event_name == 'push' && github.ref == 'refs/heads/main'",
                "permissions": {"contents": "read", "packages": "write"},
                "steps": [{"uses": CHECKOUT, "with": {"persist-credentials": False}}],
            },
        },
    }
    return document


class WorkflowTests(unittest.TestCase):
    def assertProblem(self, document: dict, fragment: str) -> None:
        problems = MODULE.check_workflow(document, "ci.yml")
        self.assertTrue(any(fragment in problem for problem in problems), problems)

    def test_valid_workflow(self) -> None:
        self.assertEqual(MODULE.check_workflow(workflow(), "ci.yml"), [])

    def test_rejects_deploy_job_returning_to_ci(self) -> None:
        document = workflow()
        document["jobs"]["deploy-dev"] = {
            "runs-on": "ubuntu-latest",
            "permissions": {"contents": "read"},
            "steps": [{"uses": CHECKOUT, "with": {"persist-credentials": False}}],
        }
        self.assertProblem(document, "deploy jobs are forbidden")
        document = workflow()
        document["jobs"]["release"] = {
            "name": "deploy production",
            "runs-on": "ubuntu-latest",
            "permissions": {"contents": "read"},
            "steps": [{"uses": CHECKOUT, "with": {"persist-credentials": False}}],
        }
        self.assertProblem(document, "deploy jobs are forbidden")

    def test_rejects_deployment_environment_and_ssh_deploy_references(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["environment"] = "dev"
        self.assertProblem(document, "deployment environments are forbidden")
        for marker in (
            "python3 scripts/deployment/ssh_runner.py",
            "python3 scripts/deployment/ssh_entry.py",
            "python3 scripts/deployment/ssh_protocol.py",
            "echo vars.TTXVPN_DEV_DEPLOY_ENABLED",
            "echo ttxvpn-dev-deploy",
            "echo DEV_SSH_HOST",
        ):
            document = workflow()
            document["jobs"]["verify"]["steps"].append({
                "env": {"DEV_SSH_PRIVATE_KEY": "${{ secrets.DEV_SSH_PRIVATE_KEY }}"},
                "run": marker,
            })
            self.assertProblem(document, "server deploy reference")

    def test_allows_deploy_unit_test_invocation(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["steps"].append({
            "run": "python3 scripts/deployment/test_deploy.py",
        })
        self.assertEqual(MODULE.check_workflow(document, "ci.yml"), [])

    def test_rejects_renamed_deployment_job_deploy_cli_ssh_and_secrets(self) -> None:
        document = workflow()
        document["jobs"]["deployment"] = {
            "runs-on": "ubuntu-latest",
            "permissions": {"contents": "read"},
            "steps": [{"uses": CHECKOUT, "with": {"persist-credentials": False}}],
        }
        self.assertProblem(document, "deploy jobs are forbidden")

        for command, fragment in (
            ("python3 scripts/deployment/deploy.py --once --token-stdin", "deploy CLI invocation"),
            ("python3 scripts.deployment.deploy --plan", "deploy CLI invocation"),
            ("ssh deploy@dev.example true", "remote execution"),
            ("scp image.tar deploy@dev:/tmp/", "remote execution"),
        ):
            document = workflow()
            document["jobs"]["publish"] = {
                "runs-on": "ubuntu-latest",
                "if": "github.event_name == 'push' && github.ref == 'refs/heads/main'",
                "permissions": {"contents": "read"},
                "steps": [
                    {"uses": CHECKOUT, "with": {"persist-credentials": False}},
                    {"run": command},
                ],
            }
            self.assertProblem(document, fragment)

        document = workflow()
        document["jobs"]["verify"]["steps"].append({
            "uses": "appleboy/ssh-action@" + "a" * 40,
            "with": {"persist-credentials": False},
        })
        self.assertProblem(document, "deploy/SSH action")

        document = workflow()
        document["jobs"]["publish"] = {
            "runs-on": "ubuntu-latest",
            "if": "github.event_name == 'push' && github.ref == 'refs/heads/main'",
            "permissions": {"contents": "read"},
            "steps": [
                {"env": {"SSH_PRIVATE_KEY": "${{ secrets.GITHUB_TOKEN }}"}, "run": "true"},
            ],
        }
        self.assertProblem(document, "deploy/SSH environment variable")

        document = workflow()
        document["jobs"]["publish"] = {
            "runs-on": "ubuntu-latest",
            "if": "github.event_name == 'push' && github.ref == 'refs/heads/main'",
            "permissions": {"contents": "read"},
            "steps": [{
                "env": {"X": "${{ secrets['DEPLOY_KEY'] }}"},
                "run": "true",
            }],
        }
        self.assertProblem(document, "deploy/SSH reference")

    def test_rejects_env_indirection_and_scp_sftp_actions(self) -> None:
        for command, fragment in (
            ("python3 scripts/deployment/deploy.py --once", "deploy CLI invocation"),
            ("ssh user@host true", "remote execution"),
            ("scp payload host:/tmp/", "remote execution"),
        ):
            document = workflow()
            document["jobs"]["verify"]["env"] = {"CMD": command}
            document["jobs"]["verify"]["steps"].append({"run": "$CMD"})
            self.assertProblem(document, fragment)
            document = workflow()
            document["env"] = {"CMD": command}
            document["jobs"]["verify"]["steps"].append({"run": "$CMD"})
            self.assertProblem(document, fragment)
        for action in ("appleboy/scp-action", "appleboy/sftp-action"):
            document = workflow()
            document["jobs"]["publish"] = {
                "runs-on": "ubuntu-latest",
                "if": "github.event_name == 'push' && github.ref == 'refs/heads/main'",
                "permissions": {"contents": "read"},
                "steps": [{
                    "uses": action + "@" + "a" * 40,
                    "with": {"key": "${{ secrets.MY_KEY }}"},
                }],
            }
            self.assertProblem(document, "deploy/SSH action")

    def test_repository_workflow_is_ci_only_with_eight_jobs(self) -> None:
        import yaml
        workflow_path = HERE.parent.parent / ".github/workflows/ci.yml"
        document = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
        self.assertEqual(MODULE.check_workflow(document, "ci.yml"), [])
        self.assertEqual(set(document["jobs"]), {
            "verify", "backend", "backup", "frontend", "bot",
            "security", "images", "manifest",
        })
        bot_build = next(
            step for step in document["jobs"]["images"]["steps"]
            if step.get("name") == "Build bot candidate"
        )
        self.assertEqual(bot_build["with"]["target"], "runtime")
        self.assertEqual(bot_build["with"]["context"], "services/bot")

    def test_rejects_secret_in_ungated_with_and_bracket_syntax(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["steps"].append({
            "uses": CHECKOUT,
            "with": {
                "token": "${{ secrets['GITHUB_TOKEN'] }}",
                "persist-credentials": False,
            },
        })
        self.assertProblem(document, "secrets in step env/with require")

    def test_rejects_secrets_in_job_or_top_level_env(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["env"] = {"X": "${{ secrets.GITHUB_TOKEN }}"}
        self.assertProblem(document, "secrets forbidden in job env")
        document = workflow()
        document["env"] = {"X": "${{ secrets.GITHUB_TOKEN }}"}
        self.assertProblem(document, "secrets are forbidden in top-level env")

    def test_rejects_unpinned_action(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["steps"][0]["uses"] = "actions/checkout@v7"
        self.assertProblem(document, "not pinned")

    def test_rejects_missing_persist_credentials(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["steps"][0]["with"] = {}
        self.assertProblem(document, "persist-credentials")

    def test_rejects_pull_request_target(self) -> None:
        document = workflow()
        document["on"]["pull_request_target"] = {}
        self.assertProblem(document, "pull_request_target")

    def test_rejects_workflow_run(self) -> None:
        document = workflow()
        document["on"]["workflow_run"] = {"workflows": ["other"]}
        self.assertProblem(document, "workflow_run")

    def test_rejects_non_empty_top_permissions(self) -> None:
        document = workflow()
        document["permissions"] = {"contents": "write"}
        self.assertProblem(document, "top-level permissions")

    def test_rejects_write_scope_outside_publish(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["permissions"] = {"contents": "write"}
        self.assertProblem(document, "write scope contents")

    def test_rejects_write_all(self) -> None:
        document = workflow()
        document["jobs"]["images"]["permissions"] = "write-all"
        self.assertProblem(document, "permissions must be a mapping")

    def test_rejects_continue_on_error(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["steps"][1]["continue-on-error"] = True
        self.assertProblem(document, "continue-on-error")

    def test_rejects_self_hosted(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["runs-on"] = "self-hosted"
        self.assertProblem(document, "self-hosted")

    def test_rejects_untrusted_expression_in_run(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["steps"][1]["run"] = "echo ${{ github.event.issue.title }}"
        self.assertProblem(document, "untrusted expression")

    def test_rejects_list_form_pull_request_target(self) -> None:
        document = workflow()
        document["on"] = ["push", "pull_request_target"]
        self.assertProblem(document, "pull_request_target")

    def test_rejects_tainted_env_indirection(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["env"] = {
            "TITLE": "${{ github.event.issue.title }}",
        }
        document["jobs"]["verify"]["steps"][1]["run"] = 'echo "$TITLE"'
        self.assertProblem(document, "tainted env TITLE")

    def test_rejects_packages_write_without_main_gate(self) -> None:
        document = workflow()
        del document["jobs"]["images"]["if"]
        self.assertProblem(document, "packages write must be gated")

    def test_rejects_or_alternative_in_packages_gate(self) -> None:
        document = workflow()
        document["jobs"]["images"]["if"] = (
            "github.event_name == 'push' || github.ref == 'refs/heads/main'"
        )
        self.assertProblem(document, "packages write must be gated")

    def test_rejects_tainted_env_with_default_expansion(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["env"] = {"TITLE": "${{ github.event.issue.title }}"}
        document["jobs"]["verify"]["steps"][1]["run"] = 'echo "${TITLE:-fallback}"'
        self.assertProblem(document, "tainted env TITLE")

    def test_rejects_missing_concurrency(self) -> None:
        document = workflow()
        del document["concurrency"]
        self.assertProblem(document, "concurrency")

    def test_rejects_top_level_cancel_in_progress_true(self) -> None:
        document = workflow()
        document["concurrency"]["cancel-in-progress"] = True
        self.assertProblem(document, "cancel active work")

    def test_rejects_docker_tag_without_digest(self) -> None:
        document = workflow()
        document["jobs"]["verify"]["steps"].append({"uses": "docker://alpine:3.20"})
        self.assertProblem(document, "not pinned")


if __name__ == "__main__":
    unittest.main()

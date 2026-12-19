import assert from "node:assert/strict";
import test from "node:test";
import {
  UPDATE_RUNBOOK_REFERENCE,
  isMixedVersionSet,
  normalizeVersionStatus,
  updateErrorCode,
} from "./update-status.ts";

test("normalizeVersionStatus keeps every known status", () => {
  for (const status of ["current", "outdated", "legacy", "ahead", "unknown"] as const) {
    assert.equal(normalizeVersionStatus(status), status);
  }
});

test("normalizeVersionStatus treats unknown or garbage values as unknown", () => {
  assert.equal(normalizeVersionStatus(undefined), "unknown");
  assert.equal(normalizeVersionStatus(null), "unknown");
  assert.equal(normalizeVersionStatus(""), "unknown");
  assert.equal(normalizeVersionStatus("CURRENT"), "unknown");
  assert.equal(normalizeVersionStatus("garbage"), "unknown");
  assert.equal(normalizeVersionStatus(1), "unknown");
  assert.equal(normalizeVersionStatus({ status: "current" }), "unknown");
});

test("isMixedVersionSet is false for an empty or uniform set", () => {
  assert.equal(isMixedVersionSet([]), false);
  assert.equal(isMixedVersionSet(["current"]), false);
  assert.equal(isMixedVersionSet(["current", "current"]), false);
  assert.equal(isMixedVersionSet(["legacy", "legacy", "legacy"]), false);
});

test("isMixedVersionSet is true when distinct statuses are present", () => {
  assert.equal(isMixedVersionSet(["current", "legacy"]), true);
  assert.equal(isMixedVersionSet(["unknown", "current"]), true);
  assert.equal(isMixedVersionSet(["current", "outdated", "ahead"]), true);
});

test("isMixedVersionSet also compares the observed versions", () => {
  assert.equal(isMixedVersionSet(["unknown", "unknown"], [null, "1.0.0"]), true);
  assert.equal(isMixedVersionSet(["unknown", "unknown"], [null, null]), false);
  assert.equal(isMixedVersionSet(["current", "current"], ["1.0.0", "1.0.0"]), false);
  assert.equal(isMixedVersionSet(["current", "current"], ["1.0.0", "1.0.1"]), true);
});

test("updateErrorCode keeps only known backend error codes", () => {
  const known = [
    "update_settings_conflict",
    "github_auth_failed",
    "github_token_required",
    "github_repository_unavailable",
    "github_response_invalid",
    "github_unavailable",
    "telegram_delivery_failed",
    "notification_disabled",
  ];
  for (const code of known) {
    assert.equal(updateErrorCode(code), code);
  }
  assert.equal(updateErrorCode(` ${known[0]} `), known[0]);
  assert.equal(updateErrorCode(null), null);
  assert.equal(updateErrorCode(undefined), null);
  assert.equal(updateErrorCode(""), null);
  assert.equal(updateErrorCode("unknown_error"), null);
});

test("the runbook reference points at the project runbook", () => {
  assert.equal(UPDATE_RUNBOOK_REFERENCE, "docs/releases.md");
});

import assert from "node:assert/strict";
import test from "node:test";
import { mergeConfirmErrorKey, shouldKeepMergeChallenge } from "./merge-confirm-error.ts";

test("maps an active subscription delivery conflict to a localized retry message", () => {
  assert.equal(mergeConfirmErrorKey(409, "user_provisioning_in_progress"), "merge_provisioning_in_progress");
  assert.equal(shouldKeepMergeChallenge(409, "user_provisioning_in_progress"), true);
});

test("maps account changes and keeps generic handling for other merge failures", () => {
  assert.equal(mergeConfirmErrorKey(409, "account_changed_retry"), "merge_account_changed_retry");
  assert.equal(shouldKeepMergeChallenge(409, "account_changed_retry"), true);
  assert.equal(mergeConfirmErrorKey(409, "challenge_invalid_or_expired"), "merge_error");
  assert.equal(mergeConfirmErrorKey(502, "user_provisioning_in_progress"), "merge_error");
  assert.equal(shouldKeepMergeChallenge(409, "challenge_invalid_or_expired"), false);
});

import { test } from "node:test";
import assert from "node:assert/strict";
import {
  visibleConflictActions,
  isValidSelectTargetCandidate,
  buildConflictResolutionInput,
  InvalidConflictActionError,
} from "./migration-conflict-resolution.ts";
import type { MigrationConflictActionName, MigrationItemOut } from "./api/admin-migrations.ts";

function makeItem(overrides: Partial<MigrationItemOut> = {}): MigrationItemOut {
  return {
    id: 1,
    source_user_id: 100,
    source_subscription_id: null,
    target_user_id: null,
    status: "conflict",
    existing_user_action: null,
    error_code: "canonical_subscription_missing_end_date",
    warning_codes: [],
    user_status: null,
    effective_active: null,
    allowed_conflict_actions: ["skip"],
    conflicting_target_user_ids: null,
    conflict_resolution: null,
    ...overrides,
  };
}

test("visibleConflictActions returns only the allowed skip action", () => {
  const item = makeItem({ allowed_conflict_actions: ["skip"] });
  assert.deepEqual(visibleConflictActions(item), ["skip"]);
});

test("visibleConflictActions preserves the allowed sync_except_device_limit action", () => {
  const item = makeItem({
    error_code: "existing_device_addon_exceeds_source_limit",
    allowed_conflict_actions: ["skip", "sync_except_device_limit"],
  });
  const actions = visibleConflictActions(item);
  assert.equal(actions.length, 2);
  assert.ok(actions.includes("skip"));
  assert.ok(actions.includes("sync_except_device_limit"));
});

test("visibleConflictActions preserves the allowed select_target action", () => {
  const item = makeItem({
    error_code: "multiple_target_users_matched",
    allowed_conflict_actions: ["skip", "select_target"],
    conflicting_target_user_ids: [501, 502],
  });
  const actions = visibleConflictActions(item);
  assert.equal(actions.length, 2);
  assert.ok(actions.includes("skip"));
  assert.ok(actions.includes("select_target"));
});

test("visibleConflictActions excludes actions absent from allowed_conflict_actions", () => {
  // Even though the item carries candidate ids, select_target isn't allowed here —
  // the panel must not infer permission from candidate presence.
  const item = makeItem({
    allowed_conflict_actions: ["skip"],
    conflicting_target_user_ids: [501, 502],
  });
  assert.deepEqual(visibleConflictActions(item), ["skip"]);
});

test("isValidSelectTargetCandidate accepts only listed target IDs", () => {
  const item = makeItem({ conflicting_target_user_ids: [501, 502] });
  assert.equal(isValidSelectTargetCandidate(item, 501), true);
  assert.equal(isValidSelectTargetCandidate(item, 999), false);
});

test("isValidSelectTargetCandidate rejects an item without target IDs", () => {
  const item = makeItem({ conflicting_target_user_ids: null });
  assert.equal(isValidSelectTargetCandidate(item, 501), false);
});

test("buildConflictResolutionInput creates a skip payload", () => {
  const item = makeItem({ allowed_conflict_actions: ["skip"] });
  assert.deepEqual(buildConflictResolutionInput(item, "skip"), {
    code: "canonical_subscription_missing_end_date",
    action: "skip",
  });
});

test("buildConflictResolutionInput creates the device-limit exception payload", () => {
  const item = makeItem({
    error_code: "existing_device_addon_exceeds_source_limit",
    allowed_conflict_actions: ["skip", "sync_except_device_limit"],
  });
  assert.deepEqual(buildConflictResolutionInput(item, "sync_except_device_limit"), {
    code: "existing_device_addon_exceeds_source_limit",
    action: "sync_except_device_limit",
  });
});

test("buildConflictResolutionInput includes the selected target user ID", () => {
  const item = makeItem({
    error_code: "multiple_target_users_matched",
    allowed_conflict_actions: ["skip", "select_target"],
    conflicting_target_user_ids: [501, 502],
  });
  assert.deepEqual(buildConflictResolutionInput(item, "select_target", 502), {
    code: "multiple_target_users_matched",
    action: "select_target",
    user_id: 502,
  });
});

test("buildConflictResolutionInput rejects a target user ID outside the candidate list", () => {
  const item = makeItem({
    error_code: "multiple_target_users_matched",
    allowed_conflict_actions: ["skip", "select_target"],
    conflicting_target_user_ids: [501, 502],
  });
  assert.throws(() => buildConflictResolutionInput(item, "select_target", 999), InvalidConflictActionError);
});

test("buildConflictResolutionInput rejects select_target without a user ID", () => {
  const item = makeItem({
    error_code: "multiple_target_users_matched",
    allowed_conflict_actions: ["skip", "select_target"],
    conflicting_target_user_ids: [501, 502],
  });
  assert.throws(() => buildConflictResolutionInput(item, "select_target"), InvalidConflictActionError);
});

test("buildConflictResolutionInput rejects an action absent from allowed_conflict_actions", () => {
  const item = makeItem({ allowed_conflict_actions: ["skip"] });
  assert.throws(
    () => buildConflictResolutionInput(item, "sync_except_device_limit" as MigrationConflictActionName),
    InvalidConflictActionError
  );
});

test("buildConflictResolutionInput rejects an item without an error code", () => {
  const item = makeItem({ error_code: null, allowed_conflict_actions: ["skip"] });
  assert.throws(() => buildConflictResolutionInput(item, "skip"), InvalidConflictActionError);
});

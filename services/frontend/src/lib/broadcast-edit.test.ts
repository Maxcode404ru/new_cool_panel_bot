import assert from "node:assert/strict";
import test from "node:test";
import type { AdminBroadcast } from "./api/admin-broadcasts.ts";
import {
  broadcastEditMode,
  broadcastErrorBody,
  buildBroadcastPatch,
  draftFromBroadcast,
  hasPendingTelegramWork,
  resolveBroadcastError,
  utc3LocalToUtcIso,
  utcIsoToUtc3Local,
} from "./broadcast-edit.ts";

function broadcast(overrides: Partial<AdminBroadcast> = {}): AdminBroadcast {
  return {
    id: 7,
    body_markdown: "Hello",
    media_asset_id: null,
    target_category: "all",
    target_ref_id: null,
    silent: false,
    scheduled_at: "2026-11-01T09:00:00+00:00",
    status: "scheduled",
    sent_at: null,
    total_recipients: 0,
    sent_count: 0,
    dnd_count: 0,
    blocked_count: 0,
    error_count: 0,
    created_at: "2026-10-30T09:00:00+00:00",
    edited_at: null,
    deleted_at: null,
    telegram_pending_count: 0,
    ...overrides,
  };
}

// ── Admin local time ──

test("utc3LocalToUtcIso and utcIsoToUtc3Local round-trip the UTC+3 input value", () => {
  assert.equal(utc3LocalToUtcIso("2026-11-01T12:00"), "2026-11-01T09:00:00.000Z");
  assert.equal(utcIsoToUtc3Local("2026-11-01T09:00:00+00:00"), "2026-11-01T12:00");
  assert.equal(utcIsoToUtc3Local("2026-12-31T22:30:00Z"), "2027-01-01T01:30");
});

// ── Editability ──

test("broadcastEditMode follows the backend status rules", () => {
  assert.equal(broadcastEditMode(broadcast({ status: "draft" })), "pending");
  assert.equal(broadcastEditMode(broadcast({ status: "scheduled" })), "pending");
  assert.equal(broadcastEditMode(broadcast({ status: "sent" })), "delivered");
  assert.equal(broadcastEditMode(broadcast({ status: "failed" })), "delivered");
  assert.equal(broadcastEditMode(broadcast({ status: "sending" })), null);
  assert.equal(broadcastEditMode(broadcast({ status: "sent", deleted_at: "2026-10-30T10:00:00Z" })), null);
});

test("broadcastEditMode hides editing for a backend without the edit contract", () => {
  assert.equal(broadcastEditMode(broadcast({ telegram_pending_count: undefined })), null);
});

test("hasPendingTelegramWork detects removal and pending Telegram updates", () => {
  assert.equal(hasPendingTelegramWork([broadcast()]), false);
  assert.equal(hasPendingTelegramWork([broadcast({ telegram_pending_count: 3 })]), true);
  assert.equal(hasPendingTelegramWork([broadcast({ deleted_at: "2026-10-30T10:00:00Z" })]), true);
  assert.equal(hasPendingTelegramWork([broadcast({ telegram_pending_count: undefined })]), false);
});

// ── Patch building ──

test("buildBroadcastPatch sends nothing for an unchanged draft", () => {
  const original = broadcast({ target_category: "campaign", target_ref_id: 4 });
  assert.deepEqual(buildBroadcastPatch(original, draftFromBroadcast(original)), {});
});

test("buildBroadcastPatch sends every changed field of a scheduled broadcast", () => {
  const original = broadcast({ media_asset_id: 5 });
  const patch = buildBroadcastPatch(original, {
    body_markdown: "Updated",
    media_asset_id: null,
    target_category: "privilege",
    target_ref_id: 2,
    silent: true,
    scheduled_local: "2026-11-02T15:30",
  });
  assert.deepEqual(patch, {
    body_markdown: "Updated",
    media_asset_id: null,
    target_category: "privilege",
    target_ref_id: 2,
    silent: true,
    scheduled_at: "2026-11-02T12:30:00.000Z",
  });
});

test("buildBroadcastPatch clears target_ref_id for audiences without a reference", () => {
  const original = broadcast({ target_category: "campaign", target_ref_id: 4 });
  const patch = buildBroadcastPatch(original, { ...draftFromBroadcast(original), target_category: "active" });
  assert.deepEqual(patch, { target_category: "active", target_ref_id: null });
});

test("buildBroadcastPatch limits a sent broadcast to text and media replacement", () => {
  const original = broadcast({ status: "sent", media_asset_id: 5, scheduled_at: null });
  const patch = buildBroadcastPatch(original, {
    ...draftFromBroadcast(original),
    body_markdown: "Fixed",
    media_asset_id: 9,
    silent: true,
    target_category: "trial",
    scheduled_local: "2026-11-02T15:30",
  });
  assert.deepEqual(patch, { body_markdown: "Fixed", media_asset_id: 9 });
});

test("buildBroadcastPatch never adds or removes media of a sent broadcast", () => {
  const withMedia = broadcast({ status: "sent", media_asset_id: 5 });
  assert.deepEqual(buildBroadcastPatch(withMedia, { ...draftFromBroadcast(withMedia), media_asset_id: null }), {});
  const withoutMedia = broadcast({ status: "failed" });
  assert.deepEqual(buildBroadcastPatch(withoutMedia, { ...draftFromBroadcast(withoutMedia), media_asset_id: 3 }), {});
});

test("buildBroadcastPatch returns nothing for a broadcast that cannot be edited", () => {
  const sending = broadcast({ status: "sending" });
  assert.deepEqual(buildBroadcastPatch(sending, { ...draftFromBroadcast(sending), body_markdown: "x" }), {});
});

// ── Errors ──

test("broadcastErrorBody passes only known backend codes and the body length limit", () => {
  assert.deepEqual(broadcastErrorBody("broadcast_field_locked", "update_failed"), { error: "broadcast_field_locked" });
  assert.deepEqual(broadcastErrorBody({ code: "broadcast_body_too_long", max_length: 1024 }, "update_failed"), {
    error: "broadcast_body_too_long",
    max_length: 1024,
  });
  assert.deepEqual(broadcastErrorBody("Broadcast not found", "update_failed"), { error: "update_failed" });
  assert.deepEqual(broadcastErrorBody({ code: "other", max_length: 1 }, "delete_failed"), { error: "delete_failed" });
  assert.deepEqual(broadcastErrorBody(undefined, "create_failed"), { error: "create_failed" });
});

test("resolveBroadcastError renders localized text and the length limit", () => {
  const messages = {
    fallback: "fallback",
    broadcast_body_too_long: "max {max}",
    broadcast_not_editable: "not editable",
  };
  assert.equal(resolveBroadcastError({ error: "broadcast_body_too_long", max_length: 4096 }, messages), "max 4096");
  assert.equal(resolveBroadcastError({ error: "broadcast_not_editable" }, messages), "not editable");
  assert.equal(resolveBroadcastError({ error: "scheduled_at_in_past" }, messages), "fallback");
  assert.equal(resolveBroadcastError({ error: "secret" }, messages), "fallback");
  assert.equal(resolveBroadcastError(null, messages), "fallback");
});

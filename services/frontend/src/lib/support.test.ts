import assert from "node:assert/strict";
import test from "node:test";
import {
  hasPendingTicketReply,
  normalizeAdminSupportPendingCount,
  ticketClosureLabelKey,
} from "./support-ticket-status.ts";

test("hasPendingTicketReply marks an open ticket addressed to the current side", () => {
  assert.equal(
    hasPendingTicketReply("open", [{ sender_type: "user" }, { sender_type: "admin" }], "admin"),
    true,
  );
  assert.equal(
    hasPendingTicketReply("open", [{ sender_type: "user" }, { sender_type: "admin" }], "user"),
    false,
  );
});

test("hasPendingTicketReply ignores closed and empty tickets", () => {
  assert.equal(hasPendingTicketReply("closed", [{ sender_type: "user" }], "user"), false);
  assert.equal(hasPendingTicketReply("open", [], "user"), false);
});

test("ticketClosureLabelKey distinguishes admin, auto and user closure", () => {
  assert.equal(ticketClosureLabelKey("admin"), "closed_by_admin");
  assert.equal(ticketClosureLabelKey("auto"), "closed_by_auto");
  assert.equal(ticketClosureLabelKey("user"), "closed_by_user");
  assert.equal(ticketClosureLabelKey(null), null);
  assert.equal(ticketClosureLabelKey(undefined), null);
  assert.equal(ticketClosureLabelKey("unknown"), "closed_by_user");
});

test("normalizeAdminSupportPendingCount accepts only positive safe integers", () => {
  assert.equal(normalizeAdminSupportPendingCount({ pending_count: 3 }), 3);
  for (const value of [
    { pending_count: 0 },
    { pending_count: -1 },
    { pending_count: 1.5 },
    { pending_count: "3" },
    { pending_count: Number.MAX_SAFE_INTEGER + 1 },
    {},
    null,
    "3",
  ]) {
    assert.equal(normalizeAdminSupportPendingCount(value), 0, `rejects ${JSON.stringify(value)}`);
  }
});

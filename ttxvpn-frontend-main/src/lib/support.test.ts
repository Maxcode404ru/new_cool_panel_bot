import assert from "node:assert/strict";
import test from "node:test";
import { hasPendingTicketReply } from "./support-ticket-status.ts";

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

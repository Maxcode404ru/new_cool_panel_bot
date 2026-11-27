import assert from "node:assert/strict";
import test from "node:test";
import type { Ticket } from "./api/support.ts";
import { mergeSupportTicketMessage, parseSupportTicketMessageEvent } from "./support-ticket-events.ts";

const validEvent = {
  ticket_id: 12,
  message_id: 45,
  sender_type: "admin",
  text: "Ответ поддержки",
  has_image: false,
  image_ids: [73, 74],
  created_at: "2026-09-15T10:20:30Z",
};

const ticket: Ticket = {
  id: 12,
  category: "other",
  status: "open",
  created_at: "2026-09-15T09:00:00Z",
  updated_at: "2026-09-15T09:05:00Z",
  messages: [
    {
      id: 44,
      sender_type: "user",
      text: "Вопрос",
      has_image: false,
      created_at: "2026-09-15T09:05:00Z",
    },
  ],
};

test("parses a valid admin ticket message event", () => {
  assert.deepEqual(parseSupportTicketMessageEvent(validEvent), validEvent);
});

test("rejects malformed or non-admin ticket message events", () => {
  assert.equal(parseSupportTicketMessageEvent(null), null);
  assert.equal(parseSupportTicketMessageEvent({ ...validEvent, ticket_id: 0 }), null);
  assert.equal(parseSupportTicketMessageEvent({ ...validEvent, message_id: 1.5 }), null);
  assert.equal(parseSupportTicketMessageEvent({ ...validEvent, sender_type: "user" }), null);
  assert.equal(parseSupportTicketMessageEvent({ ...validEvent, text: 42 }), null);
  assert.equal(parseSupportTicketMessageEvent({ ...validEvent, has_image: "false" }), null);
  assert.equal(parseSupportTicketMessageEvent({ ...validEvent, image_ids: [1, 0] }), null);
  assert.equal(parseSupportTicketMessageEvent({ ...validEvent, created_at: "  " }), null);
});

test("parses image IDs on user messages from the admin support stream", () => {
  assert.deepEqual(parseSupportTicketMessageEvent({ ...validEvent, sender_type: "user" }, "user"), {
    ...validEvent,
    sender_type: "user",
  });
});

test("merges a new admin message and advances the ticket timestamp", () => {
  const event = parseSupportTicketMessageEvent(validEvent);
  assert.ok(event);

  assert.deepEqual(mergeSupportTicketMessage(ticket, event), {
    ...ticket,
    updated_at: event.created_at,
    messages: [
      ...ticket.messages,
      {
        id: event.message_id,
        sender_type: "admin",
        text: event.text,
        has_image: event.has_image,
        image_ids: event.image_ids,
        created_at: event.created_at,
      },
    ],
  });
});

test("does not change an unrelated or duplicate ticket message", () => {
  const event = parseSupportTicketMessageEvent(validEvent);
  assert.ok(event);

  const unrelated = { ...ticket, id: 13 };
  assert.equal(mergeSupportTicketMessage(unrelated, event), unrelated);
  const merged = mergeSupportTicketMessage(ticket, event);
  assert.equal(mergeSupportTicketMessage(merged, event), merged);
});

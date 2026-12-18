import assert from "node:assert/strict";
import test from "node:test";
import { notificationText } from "./notification-display.ts";

const t = {
  gift_purchased: "Gift purchased",
  gift_activated: "Gift activated",
  gift_refunded: "Gift refunded",
  payment_refunded: "Payment refunded",
  ticket_reply: "Support replied",
  privilege_changed: "Privilege changed",
  broadcast: "New message",
  generic: "New notification",
};

test("shows backend gift refund text only when the backend reports a refund", () => {
  assert.equal(
    notificationText(t, { type: "gift_refunded", message: "Неактивированный подарок отменён. На баланс возвращено 250.00 ₽." }),
    "Неактивированный подарок отменён. На баланс возвращено 250.00 ₽.",
  );
  assert.equal(notificationText(t, { type: "gift_refunded", message: "  " }), t.gift_refunded);
  assert.equal(notificationText(t, { type: "unknown_event", message: "ignored" }), t.generic);
});

test("shows backend payment refund text and preserves generic fallback", () => {
  assert.equal(
    notificationText(t, { type: "payment_refunded", message: "Покупка недоступна. На баланс возвращено 300.00 ₽." }),
    "Покупка недоступна. На баланс возвращено 300.00 ₽.",
  );
  assert.equal(notificationText(t, { type: "payment_refunded", message: "" }), t.payment_refunded);
});

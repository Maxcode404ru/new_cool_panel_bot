import test from "node:test";
import assert from "node:assert/strict";
import { isInternalPaymentOperation } from "./internal-payment.ts";

test("treats a zero-amount gift activation as an internal operation", () => {
  assert.equal(isInternalPaymentOperation({ provider: "gift", payment_type: "subscription" }), true);
});

test("keeps an externally paid gift purchase addressable", () => {
  assert.equal(isInternalPaymentOperation({ provider: "heleket", payment_type: "gift" }), false);
});

test("treats Stars and gift refunds as internal balance operations", () => {
  assert.equal(isInternalPaymentOperation({ provider: "stars_refund", payment_type: "balance" }), true);
  assert.equal(isInternalPaymentOperation({ provider: "gift_refund", payment_type: "balance" }), true);
});

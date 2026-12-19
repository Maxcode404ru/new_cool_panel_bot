import test from "node:test";
import assert from "node:assert/strict";
import { historyPaymentUuid, isPaymentStatusCheckSupported, parsePaymentUuid, paymentPagePath } from "./payment-page.ts";

const UUID = "48eeba56-3747-4b20-9028-4d6adda784eb";

test("payment pages are addressed only by a UUID", () => {
  assert.equal(parsePaymentUuid(UUID), UUID);
  assert.equal(parsePaymentUuid(UUID.toUpperCase()), UUID);
  for (const value of ["291", 291, "", null, undefined, `${UUID}x`, "48eeba5637474b2090284d6adda784eb", "../admin", `${UUID}/check`]) {
    assert.equal(parsePaymentUuid(value), null);
  }
  assert.equal(paymentPagePath(UUID), `/pay/${UUID}`);
});

test("history links need a provider payment and its UUID", () => {
  assert.equal(historyPaymentUuid({ uuid: UUID, payment_id: 291 }), UUID);
  assert.equal(historyPaymentUuid({ uuid: UUID, payment_id: null }), null);
  assert.equal(historyPaymentUuid({ uuid: UUID }), null);
  assert.equal(historyPaymentUuid({ uuid: null, payment_id: 291 }), null);
  assert.equal(historyPaymentUuid({ uuid: "291", payment_id: 291 }), null);
  assert.equal(historyPaymentUuid({ uuid: UUID, payment_id: 291, status: "refunded" }), null);
  assert.equal(historyPaymentUuid({ uuid: UUID, payment_id: 291, status: "completed" }), UUID);
});

test("hosted provider payment pages check status through the shared payment flow", () => {
  assert.equal(isPaymentStatusCheckSupported("cispay"), true);
  assert.equal(isPaymentStatusCheckSupported("2328pay"), true);
  assert.equal(isPaymentStatusCheckSupported("anore"), true);
  assert.equal(isPaymentStatusCheckSupported("rollypay"), true);
  assert.equal(isPaymentStatusCheckSupported("stars"), false);
});

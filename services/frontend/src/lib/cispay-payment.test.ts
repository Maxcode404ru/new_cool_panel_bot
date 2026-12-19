import assert from "node:assert/strict";
import test from "node:test";
import { CISPAY_METHOD_KEYS, isCisPayMethodKey, parseCisPayPurchaseInput, parseCisPayTopupInput, safeCisPayPaymentError } from "./cispay-payment.ts";

test("cisPay top-up keeps the decimal string and selected canonical payment method", () => {
  for (const payment_method of CISPAY_METHOD_KEYS) {
    assert.deepEqual(parseCisPayTopupInput({ amount: "500.00", payment_method }), { amount: "500.00", payment_method });
  }
  for (const value of [
    { amount: "0", payment_method: "sbp" },
    { amount: "500.001", payment_method: "sbp" },
    { amount: 500, payment_method: "sbp" },
    { amount: "500", method_key: "sbp" },
    { amount: "500", payment_method: "mir_card" },
    { amount: "500", payment_method: "card" },
  ]) assert.equal(parseCisPayTopupInput(value), null);
});

test("cisPay subscription input validates IDs and preserves every supported method", () => {
  for (const payment_method of CISPAY_METHOD_KEYS) {
    assert.deepEqual(parseCisPayPurchaseInput({ plan_id: 3, period_id: 7, payment_method, device_addon_quantity: 2 }), {
      plan_id: 3, period_id: 7, payment_method, device_addon_quantity: 2,
    });
  }
  assert.equal(parseCisPayPurchaseInput({ plan_id: 0, period_id: 7, payment_method: "sbp" }), null);
  assert.equal(parseCisPayPurchaseInput({ plan_id: 3, period_id: 7, payment_method: "sbp", device_addon_quantity: -1 }), null);
  assert.deepEqual(parseCisPayPurchaseInput({ plan_id: 3, period_id: 7, payment_method: "sbp", is_gift: true }), {
    plan_id: 3, period_id: 7, payment_method: "sbp", is_gift: true,
  });
  assert.equal(parseCisPayPurchaseInput({ plan_id: 3, period_id: 7, payment_method: "sbp", is_gift: "yes" }), null);
  assert.equal(isCisPayMethodKey("card_mir"), true);
  assert.equal(isCisPayMethodKey("crypto"), true);
  assert.equal(isCisPayMethodKey("mir_card"), false);
  assert.equal(isCisPayMethodKey("ru_card"), false);
});

test("cisPay payment error details are allowlisted", () => {
  for (const detail of [
    "cispay_not_configured", "cispay_configuration_error", "payment_provider_disabled",
    "payment_method_disabled", "account_changed_retry", "payment_amount_below_minimum", "payment_amount_above_maximum",
    "payment_provider_error", "gift_plan_not_public",
  ]) assert.equal(safeCisPayPaymentError(detail), detail);
  assert.equal(safeCisPayPaymentError("cispay_invalid_provider_response"), undefined);
  assert.equal(safeCisPayPaymentError({ message: "provider response" }), undefined);
});

import assert from "node:assert/strict";
import test from "node:test";
import {
  ANORE_METHOD_KEYS,
  isAnoreMethodKey,
  parseAnorePurchaseInput,
  parseAnoreTopupInput,
  safeAnorePaymentError,
} from "./anore-payment.ts";

test("Anore top-up preserves the amount string and every canonical method", () => {
  for (const payment_method of ANORE_METHOD_KEYS) {
    assert.deepEqual(parseAnoreTopupInput({ amount: "500.00", payment_method }), { amount: "500.00", payment_method });
  }
  for (const value of [
    null,
    [],
    { amount: "0", payment_method: "sbp" },
    { amount: "500.001", payment_method: "sbp" },
    { amount: 500, payment_method: "sbp" },
    { amount: "500", method_key: "sbp" },
    { amount: "500", payment_method: "mir_card" },
    { amount: "500", payment_method: "card" },
  ]) assert.equal(parseAnoreTopupInput(value), null);
});

test("Anore purchase validates IDs and preserves checkout flags", () => {
  for (const payment_method of ANORE_METHOD_KEYS) {
    assert.deepEqual(
      parseAnorePurchaseInput({ plan_id: 3, period_id: 7, payment_method, device_addon_quantity: 2 }),
      { plan_id: 3, period_id: 7, payment_method, device_addon_quantity: 2 },
    );
  }
  assert.deepEqual(parseAnorePurchaseInput({ plan_id: 3, period_id: 7, payment_method: "yoomoney", is_gift: true }), {
    plan_id: 3, period_id: 7, payment_method: "yoomoney", is_gift: true,
  });
  for (const patch of [
    { plan_id: 0 },
    { period_id: "7" },
    { payment_method: "card" },
    { device_addon_quantity: -1 },
    { device_addon_quantity: 0.5 },
    { is_gift: "yes" },
  ]) assert.equal(parseAnorePurchaseInput({ plan_id: 3, period_id: 7, payment_method: "sbp", ...patch }), null);
  assert.equal(isAnoreMethodKey("yoomoney"), true);
  assert.equal(isAnoreMethodKey("mir_card"), false);
  assert.equal(isAnoreMethodKey("card"), false);
});

test("Anore payment error details are allowlisted", () => {
  for (const detail of [
    "anore_not_configured", "anore_configuration_error", "payment_provider_disabled",
    "payment_method_disabled", "account_changed_retry", "payment_amount_below_minimum", "payment_amount_above_maximum",
    "payment_provider_error", "community_membership_unavailable", "gift_plan_not_public",
    "remnawave_unavailable",
  ]) assert.equal(safeAnorePaymentError(detail), detail);
  for (const detail of ["anore_invalid_provider_response", "anore_provider_error", { message: "provider response" }]) {
    assert.equal(safeAnorePaymentError(detail), undefined);
  }
});

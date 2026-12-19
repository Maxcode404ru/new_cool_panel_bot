import assert from "node:assert/strict";
import test from "node:test";
import {
  ROLLYPAY_METHOD_KEYS,
  canonicalRollyPayMethodKey,
  isRollyPayMethodKey,
  parseRollyPayPurchaseInput,
  parseRollyPayTopupInput,
  safeRollyPayPaymentError,
} from "./rollypay-payment.ts";

test("RollyPay top-up preserves the amount string and every canonical method", () => {
  for (const payment_method of ROLLYPAY_METHOD_KEYS) {
    assert.deepEqual(parseRollyPayTopupInput({ amount: "500.00", payment_method }), { amount: "500.00", payment_method });
  }
  for (const value of [
    null,
    [],
    { amount: "0", payment_method: "sbp" },
    { amount: "500.001", payment_method: "sbp" },
    { amount: 500, payment_method: "sbp" },
    { amount: "500", method_key: "sbp" },
    { amount: "500", payment_method: "yoomoney" },
  ]) assert.equal(parseRollyPayTopupInput(value), null);
});

test("RollyPay purchase validates IDs and preserves checkout flags", () => {
  for (const payment_method of ROLLYPAY_METHOD_KEYS) {
    assert.deepEqual(
      parseRollyPayPurchaseInput({ plan_id: 3, period_id: 7, payment_method, device_addon_quantity: 2 }),
      { plan_id: 3, period_id: 7, payment_method, device_addon_quantity: 2 },
    );
  }
  assert.deepEqual(parseRollyPayPurchaseInput({ plan_id: 3, period_id: 7, payment_method: "crypto", is_gift: true }), {
    plan_id: 3, period_id: 7, payment_method: "crypto", is_gift: true,
  });
  for (const patch of [
    { plan_id: 0 },
    { period_id: "7" },
    { payment_method: "yoomoney" },
    { device_addon_quantity: -1 },
    { device_addon_quantity: 0.5 },
    { is_gift: "yes" },
  ]) assert.equal(parseRollyPayPurchaseInput({ plan_id: 3, period_id: 7, payment_method: "sbp", ...patch }), null);
});

test("RollyPay card aliases normalize to the canonical MIR key", () => {
  assert.equal(canonicalRollyPayMethodKey("card"), "card_mir");
  assert.equal(canonicalRollyPayMethodKey("mir_card"), "card_mir");
  assert.equal(canonicalRollyPayMethodKey(" CARD_MIR "), "card_mir");
  assert.equal(canonicalRollyPayMethodKey("sbp"), "sbp");
  assert.equal(canonicalRollyPayMethodKey("yoomoney"), null);
  assert.equal(canonicalRollyPayMethodKey(null), null);
  assert.equal(isRollyPayMethodKey("card_mir"), true);
  assert.equal(isRollyPayMethodKey("card"), false);
  assert.equal(isRollyPayMethodKey("mir_card"), false);
});

test("RollyPay checkout requests send the canonical card key for aliases", () => {
  assert.deepEqual(
    parseRollyPayTopupInput({ amount: "100.00", payment_method: "card" }),
    { amount: "100.00", payment_method: "card_mir" },
  );
  assert.deepEqual(
    parseRollyPayPurchaseInput({ plan_id: 1, period_id: 2, payment_method: "mir_card" }),
    { plan_id: 1, period_id: 2, payment_method: "card_mir" },
  );
});

test("RollyPay payment error details are allowlisted", () => {
  for (const detail of [
    "rollypay_not_configured", "rollypay_configuration_error", "payment_provider_disabled",
    "payment_method_disabled", "account_changed_retry", "payment_amount_below_minimum", "payment_amount_above_maximum",
    "payment_provider_error", "community_membership_unavailable", "gift_plan_not_public",
    "remnawave_unavailable",
  ]) assert.equal(safeRollyPayPaymentError(detail), detail);
  for (const detail of ["rollypay_invalid_provider_response", "rollypay_provider_error", { message: "provider response" }]) {
    assert.equal(safeRollyPayPaymentError(detail), undefined);
  }
});

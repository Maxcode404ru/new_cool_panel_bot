import assert from "node:assert/strict";
import test from "node:test";
import { parsePayment2328PurchaseInput, parsePayment2328TopupInput, safePayment2328PaymentError } from "./2328pay-payment.ts";

test("2328pay top-up keeps the decimal string amount without a method field", () => {
  assert.deepEqual(parsePayment2328TopupInput({ amount: "500.00", method_key: "sbp" }), { amount: "500.00" });
  for (const amount of ["0", "-1", "1.234", "12345678901", 500, "abc"]) assert.equal(parsePayment2328TopupInput({ amount }), null);
});

test("2328pay subscription keeps plan, period and device add-ons only", () => {
  assert.deepEqual(parsePayment2328PurchaseInput({ plan_id: 3, period_id: 7, device_addon_quantity: 2, telegram_id: 1 }), { plan_id: 3, period_id: 7, device_addon_quantity: 2 });
  assert.deepEqual(parsePayment2328PurchaseInput({ plan_id: 3, period_id: 7 }), { plan_id: 3, period_id: 7 });
  assert.deepEqual(parsePayment2328PurchaseInput({ plan_id: 3, period_id: 7, is_gift: true }), { plan_id: 3, period_id: 7, is_gift: true });
  assert.equal(parsePayment2328PurchaseInput({ plan_id: 3, period_id: 7, is_gift: 1 }), null);
  assert.equal(parsePayment2328PurchaseInput({ plan_id: 0, period_id: 7 }), null);
  assert.equal(parsePayment2328PurchaseInput({ plan_id: 3, period_id: 7, device_addon_quantity: 1.5 }), null);
});

test("2328pay error details are allowlisted", () => {
  for (const detail of [
    "2328pay_not_configured", "2328pay_configuration_error", "payment_provider_disabled",
    "payment_method_disabled", "gift_plan_not_public", "account_changed_retry",
  ]) {
    assert.equal(safePayment2328PaymentError(detail), detail);
  }
  assert.equal(safePayment2328PaymentError("2328pay_invalid_provider_response"), undefined);
  assert.equal(safePayment2328PaymentError({ message: "raw" }), undefined);
});

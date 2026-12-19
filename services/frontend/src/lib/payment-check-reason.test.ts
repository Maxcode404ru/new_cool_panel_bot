import test from "node:test";
import assert from "node:assert/strict";
import { nextPaymentCheckReason, paymentCheckReasonKey } from "./payment-check-reason.ts";

test("known payment-check failure reasons map to localized copy keys", () => {
  for (const reason of [
    "anore_payment_amount_mismatch",
    "2328pay_payment_amount_mismatch",
    "cispay_payment_amount_mismatch",
    "moxin_payment_amount_mismatch",
    "rollypay_payment_amount_mismatch",
    "futurepay_payment_amount_mismatch",
  ]) {
    assert.equal(paymentCheckReasonKey(reason), "check_reason_amount_mismatch");
  }
  assert.equal(paymentCheckReasonKey("provider_check_failed"), "check_reason_provider_failed");
});

test("missing, null, and unknown payment-check reasons map to no message", () => {
  for (const reason of [
    null,
    undefined,
    "",
    "error",
    "anore_payment_amount_mismatch_extra",
    "anore_payment_amount_mismatch ",
    "PROVIDER_CHECK_FAILED",
    "some_provider_failure",
    "rollypay_payment_identity_mismatch",
    "rollypay_unknown_payment_status",
    42,
  ]) {
    assert.equal(paymentCheckReasonKey(reason), null);
  }
});

test("a check reason survives cooldown and unknown errors but not a definitive answer", () => {
  const amount = "check_reason_amount_mismatch" as const;
  const failed = "check_reason_provider_failed" as const;

  assert.equal(nextPaymentCheckReason(null, "error", "anore_payment_amount_mismatch"), amount);
  assert.equal(nextPaymentCheckReason(amount, "error", "futurepay_payment_amount_mismatch"), amount);
  assert.equal(nextPaymentCheckReason(amount, "error", "provider_check_failed"), failed);
  assert.equal(nextPaymentCheckReason(amount, "error", "unknown_code"), amount);
  assert.equal(nextPaymentCheckReason(amount, "error", null), amount);
  assert.equal(nextPaymentCheckReason(amount, "cooldown", null), amount);
  assert.equal(nextPaymentCheckReason(amount, "unsupported", null), amount);
  assert.equal(nextPaymentCheckReason(amount, "not_found", null), amount);
  assert.equal(nextPaymentCheckReason(amount, "pending", null), null);
  assert.equal(nextPaymentCheckReason(amount, "processing", null), null);
  assert.equal(nextPaymentCheckReason(amount, "wrong_amount", null), null);
  assert.equal(nextPaymentCheckReason(amount, "completed", null), null);
  assert.equal(nextPaymentCheckReason(amount, "refunded", null), null);
  assert.equal(nextPaymentCheckReason(failed, "cancelled", null), null);
  assert.equal(nextPaymentCheckReason(null, "processing", "anore_payment_amount_mismatch"), null);
});

import test from "node:test";
import assert from "node:assert/strict";
import { paymentErrorMessage } from "./payment-errors.ts";

const messages = { payment_minimum_error: "minimum", payment_maximum_error: "maximum", payment_disabled_error: "disabled",
  payment_configuration_error: "configuration", payment_provider_error: "provider", payment_remnawave_error: "subscription", payment_cooldown_error: "wait",
  payment_account_changed_error: "retry" };

test("payment errors map Moxin contracts to local messages without leaking upstream details", () => {
  assert.equal(paymentErrorMessage(503, "moxin_not_configured", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(400, "payment_amount_below_minimum", "fallback", messages), "minimum");
  assert.equal(paymentErrorMessage(429, null, "fallback", messages), "wait");
  assert.equal(paymentErrorMessage(502, "unexpected secret payload", "fallback", messages), "fallback");
});

test("payment errors map 2328pay configuration and disabled provider codes", () => {
  assert.equal(paymentErrorMessage(503, "2328pay_not_configured", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(503, "2328pay_configuration_error", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(503, "payment_provider_disabled", "fallback", messages), "disabled");
  assert.equal(paymentErrorMessage(502, "payment_provider_error", "fallback", messages), "provider");
});

test("payment errors map cisPay configuration, minimum and provider failures", () => {
  assert.equal(paymentErrorMessage(503, "cispay_not_configured", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(503, "cispay_configuration_error", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(400, "payment_amount_below_minimum", "fallback", messages), "minimum");
  assert.equal(paymentErrorMessage(502, "payment_provider_error", "fallback", messages), "provider");
  assert.equal(paymentErrorMessage(429, "cooldown:42", "fallback", messages), "wait");
});

test("payment errors map Anore configuration and provider failures", () => {
  assert.equal(paymentErrorMessage(503, "anore_not_configured", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(503, "anore_configuration_error", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(502, "payment_provider_error", "fallback", messages), "provider");
  assert.equal(paymentErrorMessage(400, "payment_method_disabled", "fallback", messages), "disabled");
});

test("payment errors map RollyPay configuration and provider failures", () => {
  assert.equal(paymentErrorMessage(503, "rollypay_not_configured", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(503, "rollypay_configuration_error", "fallback", messages), "configuration");
  assert.equal(paymentErrorMessage(502, "payment_provider_error", "fallback", messages), "provider");
  assert.equal(paymentErrorMessage(400, "payment_amount_below_minimum", "fallback", messages), "minimum");
  assert.equal(paymentErrorMessage(400, "payment_method_disabled", "fallback", messages), "disabled");
});

test("payment errors map the public-only gift restriction", () => {
  const giftMessages = { ...messages, gift_plan_not_public: "gift" };
  assert.equal(paymentErrorMessage(400, "gift_plan_not_public", "fallback", giftMessages), "gift");
  assert.equal(paymentErrorMessage(400, "gift_plan_not_public", "fallback", messages), "fallback");
});

test("maps account_changed_retry only for HTTP 409 in cabinet payment and balance flows", () => {
  assert.equal(paymentErrorMessage(409, "account_changed_retry", "fallback", messages), "retry");
  assert.equal(paymentErrorMessage(400, "account_changed_retry", "fallback", messages), "fallback");
  assert.equal(paymentErrorMessage(409, "unknown_conflict", "fallback", messages), "fallback");
  assert.equal(paymentErrorMessage(409, "account_changed_retry", "fallback", { ...messages, payment_account_changed_error: undefined }), "fallback");
});

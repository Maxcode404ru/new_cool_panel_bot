import test from "node:test";
import assert from "node:assert/strict";
import { paymentErrorMessage } from "./payment-errors.ts";

const messages = { payment_minimum_error: "minimum", payment_maximum_error: "maximum", payment_disabled_error: "disabled",
  payment_configuration_error: "configuration", payment_provider_error: "provider", payment_remnawave_error: "subscription", payment_cooldown_error: "wait" };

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

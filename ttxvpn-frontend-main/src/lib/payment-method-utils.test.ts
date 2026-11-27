import assert from "node:assert/strict";
import test from "node:test";
import { PLATEGA_METHOD_IDS, paymentMethodDisplayLabel, publicPaymentMethodLabel } from "./payment-method-utils.ts";

test("maps only canonical Platega method keys to provider IDs", () => {
  assert.deepEqual(PLATEGA_METHOD_IDS, { sbp: 2, card_mir: 11, crypto: 13 });
});

test("prefers the admin-configured locale name for public methods", () => {
  const method = {
    display_name: "SBP",
    display_name_ru: "СБП QR-код",
    display_name_en: "SBP QR",
    method_key: "sbp",
  };
  assert.equal(publicPaymentMethodLabel(method, "ru"), "СБП QR-код");
  assert.equal(publicPaymentMethodLabel(method, "en"), "SBP QR");
});

test("falls back to the canonical backend label when a locale name is empty", () => {
  assert.equal(
    publicPaymentMethodLabel({ display_name: "CARD MIR", display_name_ru: "  ", display_name_en: null, method_key: "card_mir" }, "ru"),
    "CARD MIR",
  );
  assert.equal(publicPaymentMethodLabel({ display_name: "CRYPTO", display_name_ru: null, display_name_en: "CRYPTO" }, "ru"), "CRYPTO");
  assert.equal(publicPaymentMethodLabel({ display_name: null, method_key: "crypto" }, "en"), "CRYPTO");
  assert.equal(publicPaymentMethodLabel({ method_key: "sbp" }, "ru"), "SBP");
});

test("prefers the canonical payment method display label and falls back to the key", () => {
  assert.equal(paymentMethodDisplayLabel("CARD MIR", "card_mir"), "CARD MIR");
  assert.equal(paymentMethodDisplayLabel(null, "card_mir"), "CARD MIR");
  assert.equal(paymentMethodDisplayLabel(undefined, "sbp"), "SBP");
  assert.equal(paymentMethodDisplayLabel(null, null), null);
});

import assert from "node:assert/strict";
import test from "node:test";
import { ADMIN_PAYMENT_METHOD_DEFINITIONS, paymentMethodDefinition } from "./payment-method-catalog.ts";

test("offers only canonical provider and method pairs", () => {
  assert.deepEqual(
    ADMIN_PAYMENT_METHOD_DEFINITIONS.map(({ key, label, providers }) => ({ key, label, providers })),
    [
      { key: "sbp", label: "SBP", providers: ["platega", "moxin", "cispay", "anore", "rollypay"] },
      { key: "card_mir", label: "CARD MIR", providers: ["platega", "cispay", "anore", "rollypay"] },
      { key: "yoomoney", label: "YOOMONEY", providers: ["anore"] },
      { key: "crypto", label: "CRYPTO", providers: ["heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"] },
      { key: "stars", label: "STARS", providers: ["stars"] },
    ],
  );
});

test("removes generic card, ERIP, and legacy key catalogs", () => {
  for (const key of ["mir_card", "ru_card", "world_card", "erip", "card"] as const) {
    assert.equal(paymentMethodDefinition(key), undefined);
  }
});

test("allows cisPay for SBP, MIR card, and crypto", () => {
  for (const key of ["sbp", "card_mir", "crypto"] as const) {
    assert.equal(paymentMethodDefinition(key)?.providers.includes("cispay"), true);
  }
  assert.equal(paymentMethodDefinition("stars")?.providers.includes("cispay"), false);
});

test("allows 2328pay only for crypto", () => {
  for (const key of ["sbp", "card_mir", "stars"] as const) {
    assert.equal(paymentMethodDefinition(key)?.providers.includes("2328pay"), false);
  }
  assert.equal(paymentMethodDefinition("crypto")?.providers.includes("2328pay"), true);
});

test("allows Anore for SBP, MIR card, YooMoney, and crypto", () => {
  for (const key of ["sbp", "card_mir", "yoomoney", "crypto"] as const) {
    assert.equal(paymentMethodDefinition(key)?.providers.includes("anore"), true);
  }
  assert.deepEqual(paymentMethodDefinition("yoomoney")?.providers, ["anore"]);
  assert.equal(paymentMethodDefinition("stars")?.providers.includes("anore"), false);
});

test("allows RollyPay for SBP, MIR card, and crypto only", () => {
  for (const key of ["sbp", "card_mir", "crypto"] as const) {
    assert.equal(paymentMethodDefinition(key)?.providers.includes("rollypay"), true);
  }
  for (const key of ["yoomoney", "stars"] as const) {
    assert.equal(paymentMethodDefinition(key)?.providers.includes("rollypay"), false);
  }
});

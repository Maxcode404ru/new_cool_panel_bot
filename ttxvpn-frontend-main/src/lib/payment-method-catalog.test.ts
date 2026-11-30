import assert from "node:assert/strict";
import test from "node:test";
import { ADMIN_PAYMENT_METHOD_DEFINITIONS, paymentMethodDefinition } from "./payment-method-catalog.ts";

test("offers only canonical provider and method pairs", () => {
  assert.deepEqual(
    ADMIN_PAYMENT_METHOD_DEFINITIONS.map(({ key, label, providers }) => ({ key, label, providers })),
    [
      { key: "sbp", label: "SBP", providers: ["platega", "moxin", "cispay", "rollypay"] },
      { key: "card_mir", label: "CARD MIR", providers: ["platega", "cispay"] },
      { key: "crypto", label: "CRYPTO", providers: ["heleket", "platega", "moxin", "2328pay", "cispay"] },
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

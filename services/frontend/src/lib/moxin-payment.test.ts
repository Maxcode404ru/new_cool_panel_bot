import test from "node:test";
import assert from "node:assert/strict";
import { parseMoxinTopupInput, parseMoxinPurchaseInput, safeMoxinPaymentError, hostedPaymentQrSource } from "./moxin-payment.ts";

test("Moxin top-up keeps decimal strings and the chosen SBP/crypto identity", () => {
  for (const method_key of ["sbp", "crypto"]) {
    assert.deepEqual(parseMoxinTopupInput({ amount: "123.40", method_key, user_id: 99, currency: "USDT" }), { amount: "123.40", method_key });
  }
});

test("Moxin top-up rejects malformed amounts and unsupported payment methods", () => {
  for (const amount of [0, 100, "0.00", "-1", "1.001", "1e3", "NaN", "100000000000", null]) {
    assert.equal(parseMoxinTopupInput({ amount, method_key: "sbp" }), null);
  }
  assert.equal(parseMoxinTopupInput({ amount: "100", method_key: "card_mir" }), null);
  assert.equal(parseMoxinTopupInput(null), null);
});

test("Moxin subscription keeps plan, period, method and device add-ons without user IDs", () => {
  for (const method_key of ["sbp", "crypto"]) {
    const input = { plan_id: 10, period_id: 20, method_key, device_addon_quantity: 2 };
    assert.deepEqual(parseMoxinPurchaseInput({ ...input, telegram_id: 99 }), input);
  }
});

test("Moxin subscription preserves an explicit gift flag", () => {
  assert.deepEqual(
    parseMoxinPurchaseInput({ plan_id: 10, period_id: 20, method_key: "sbp", is_gift: true }),
    { plan_id: 10, period_id: 20, method_key: "sbp", is_gift: true },
  );
  assert.equal(parseMoxinPurchaseInput({ plan_id: 10, period_id: 20, method_key: "sbp", is_gift: "true" }), null);
});

test("Moxin subscription rejects invalid IDs, methods and fractional or negative add-ons", () => {
  const input = { plan_id: 1, period_id: 2, method_key: "crypto" };
  for (const patch of [{ plan_id: 0 }, { period_id: "2" }, { method_key: "card" }, { device_addon_quantity: -1 }, { device_addon_quantity: 0.5 }]) {
    assert.equal(parseMoxinPurchaseInput({ ...input, ...patch }), null);
  }
});

test("Moxin error details are allowlisted and never expose arbitrary provider payloads", () => {
  assert.equal(safeMoxinPaymentError("moxin_not_configured"), "moxin_not_configured");
  assert.equal(safeMoxinPaymentError("gift_plan_not_public"), "gift_plan_not_public");
  assert.equal(safeMoxinPaymentError("account_changed_retry"), "account_changed_retry");
  assert.equal(safeMoxinPaymentError({ api_key: "dummy" }), undefined);
  assert.equal(safeMoxinPaymentError("Unexpected provider response: dummy"), undefined);
});

test("hosted checkout QR accepts PNG base64 and excludes remote images or SVG", () => {
  assert.equal(hostedPaymentQrSource("iVBORw0KGgoAAA=="), "data:image/png;base64,iVBORw0KGgoAAA==");
  assert.equal(hostedPaymentQrSource(null), null);
  assert.equal(hostedPaymentQrSource("https://example.com/qr.png"), null);
  assert.equal(hostedPaymentQrSource("PHN2Zz4="), null);
});

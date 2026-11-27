import assert from "node:assert/strict";
import test from "node:test";
import { parseShortfallTopupInput } from "./shortfall-topup-input.ts";

const validBody = {
  plan_id: 10,
  period_id: 20,
  payment_provider: "platega",
  payment_method: "crypto",
  device_addon_quantity: 2,
};

test("requires a supported payment provider for shortfall top-ups", () => {
  assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: undefined }), null);
  assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: "stars" }), null);
  assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: 123 }), null);
});

test("preserves the selected provider and method in a valid shortfall input", () => {
  assert.deepEqual(parseShortfallTopupInput(validBody), validBody);
});

test("preserves an optional selected Heleket coin", () => {
  assert.deepEqual(
    parseShortfallTopupInput({ ...validBody, payment_provider: "heleket", payment_currency: "USDT" }),
    { ...validBody, payment_provider: "heleket", payment_currency: "USDT" },
  );
  assert.equal(parseShortfallTopupInput({ ...validBody, payment_currency: "" }), null);
});

test("rejects malformed shortfall bodies before the backend call", () => {
  assert.equal(parseShortfallTopupInput(null), null);
  assert.equal(parseShortfallTopupInput([]), null);
  assert.equal(parseShortfallTopupInput({ ...validBody, device_addon_quantity: -1 }), null);
  assert.equal(parseShortfallTopupInput({ ...validBody, period_id: "20" }), null);
});

test("preserves each Moxin method and ignores provider-page currency selection", () => {
  for (const method of ["sbp", "crypto"]) {
    const body = { ...validBody, payment_provider: "moxin", payment_method: method };
    assert.deepEqual(parseShortfallTopupInput({ ...body, payment_currency: "USDT:TRON" }), body);
  }
  assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: "moxin", payment_method: "card_mir" }), null);
});

test("accepts 2328pay only with crypto and never forwards a coin", () => {
  const body = { ...validBody, payment_provider: "2328pay", payment_method: "crypto" };
  assert.deepEqual(parseShortfallTopupInput({ ...body, payment_currency: "USDT" }), body);
  assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: "2328pay", payment_method: "sbp" }), null);
});

test("accepts every canonical cisPay method and ignores provider-side currency selection", () => {
  for (const method of ["sbp", "card_mir", "crypto"]) {
    const body = { ...validBody, payment_provider: "cispay", payment_method: method };
    assert.deepEqual(parseShortfallTopupInput({ ...body, payment_currency: "USDT" }), body);
  }
  for (const legacy of ["mir_card", "card", "ru_card"]) {
    assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: "cispay", payment_method: legacy }), null);
  }
});

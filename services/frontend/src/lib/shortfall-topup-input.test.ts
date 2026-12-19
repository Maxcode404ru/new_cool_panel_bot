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

test("preserves an explicit gift flag for the automatic gift purchase", () => {
  assert.deepEqual(parseShortfallTopupInput({ ...validBody, is_gift: true }), { ...validBody, is_gift: true });
  assert.equal(parseShortfallTopupInput({ ...validBody, is_gift: 1 }), null);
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

test("accepts every canonical Anore method and ignores provider-side currency selection", () => {
  for (const method of ["sbp", "card_mir", "yoomoney", "crypto"]) {
    const body = { ...validBody, payment_provider: "anore", payment_method: method };
    assert.deepEqual(parseShortfallTopupInput({ ...body, payment_currency: "RUB" }), body);
  }
  for (const legacy of ["mir_card", "card", "ru_card"]) {
    assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: "anore", payment_method: legacy }), null);
  }
});

test("accepts RollyPay methods, normalizes card aliases, and ignores provider-side currency", () => {
  for (const method of ["sbp", "card_mir", "crypto"]) {
    const body = { ...validBody, payment_provider: "rollypay", payment_method: method };
    assert.deepEqual(parseShortfallTopupInput({ ...body, payment_currency: "USDT" }), body);
  }
  for (const alias of ["card", "mir_card"]) {
    assert.deepEqual(
      parseShortfallTopupInput({ ...validBody, payment_provider: "rollypay", payment_method: alias }),
      { ...validBody, payment_provider: "rollypay", payment_method: "card_mir" },
    );
  }
  for (const prototypeKey of ["constructor", "__proto__", "toString", "hasOwnProperty", "valueOf"]) {
    assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: "rollypay", payment_method: prototypeKey }), null);
  }
  assert.equal(parseShortfallTopupInput({ ...validBody, payment_provider: "rollypay", payment_method: "yoomoney" }), null);
});

test("Platega shortfall ignores provider currency selection and rejects invalid methods", () => {
  const body = { ...validBody, payment_provider: "platega", payment_method: "crypto" };
  assert.deepEqual(parseShortfallTopupInput({ ...body, payment_currency: "USD" }), body);
  for (const legacy of ["ru_card", "card", "mir_card", "toString", "constructor", "__proto__", "hasOwnProperty"]) {
    assert.equal(parseShortfallTopupInput({ ...body, payment_method: legacy }), null);
  }
});

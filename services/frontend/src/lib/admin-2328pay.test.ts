import assert from "node:assert/strict";
import test from "node:test";
import { isPayment2328ApiKeyInput, isPayment2328ProjectUuidInput, parsePayment2328PaymentTimeout } from "./admin-2328pay.ts";

test("2328pay payment timeout accepts 5–1440 minutes and empty as reset to default", () => {
  assert.equal(parsePayment2328PaymentTimeout(""), null);
  assert.equal(parsePayment2328PaymentTimeout(" 5 "), 5);
  assert.equal(parsePayment2328PaymentTimeout("1440"), 1440);
  assert.equal(parsePayment2328PaymentTimeout("4"), undefined);
  assert.equal(parsePayment2328PaymentTimeout("1441"), undefined);
  assert.equal(parsePayment2328PaymentTimeout("60.5"), undefined);
});

test("2328pay project UUID accepts a UUID or an empty clearing value", () => {
  assert.equal(isPayment2328ProjectUuidInput("7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6"), true);
  assert.equal(isPayment2328ProjectUuidInput(""), true);
  assert.equal(isPayment2328ProjectUuidInput("project-1"), false);
});

test("2328pay API key rejects whitespace and non-ASCII characters", () => {
  assert.equal(isPayment2328ApiKeyInput("abc123_-"), true);
  assert.equal(isPayment2328ApiKeyInput(""), true);
  assert.equal(isPayment2328ApiKeyInput("abc 123"), false);
  assert.equal(isPayment2328ApiKeyInput("ключ"), false);
});

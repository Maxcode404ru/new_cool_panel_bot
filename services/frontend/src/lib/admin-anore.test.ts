import assert from "node:assert/strict";
import test from "node:test";
import { isAnoreApiKeyInput, isAnoreWebhookSecretInput, parseAnoreShopId } from "./admin-anore.ts";

test("Anore Shop ID accepts a positive signed 32-bit integer or an empty clearing value", () => {
  assert.equal(parseAnoreShopId("42"), 42);
  assert.equal(parseAnoreShopId(" 2147483647 "), 2147483647);
  assert.equal(parseAnoreShopId(""), null);
  for (const value of ["0", "-1", "1.5", "2147483648", "abc"]) assert.equal(parseAnoreShopId(value), undefined);
});

test("Anore API key requires the provider prefix and safe ASCII characters", () => {
  assert.equal(isAnoreApiKeyInput("an_test_key"), true);
  assert.equal(isAnoreApiKeyInput("an_live_key"), true);
  assert.equal(isAnoreApiKeyInput(""), true);
  assert.equal(isAnoreApiKeyInput("wrong_prefix"), false);
  assert.equal(isAnoreApiKeyInput("an_key with space"), false);
  assert.equal(isAnoreApiKeyInput(`an_${"x".repeat(4094)}`), false);
  assert.equal(isAnoreApiKeyInput("an_ключ"), false);
});

test("Anore webhook secret stays opaque ASCII without whitespace", () => {
  assert.equal(isAnoreWebhookSecretInput("whsec_test"), true);
  assert.equal(isAnoreWebhookSecretInput(""), true);
  assert.equal(isAnoreWebhookSecretInput("   "), false);
  assert.equal(isAnoreWebhookSecretInput("secret with space"), false);
  assert.equal(isAnoreWebhookSecretInput("секрет"), false);
});

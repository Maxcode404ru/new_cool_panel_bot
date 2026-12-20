import assert from "node:assert/strict";
import test from "node:test";
import { isRollyPayApiKeyInput, isRollyPayWebhookSecretInput } from "./admin-rollypay.ts";

test("RollyPay API key accepts safe ASCII with or without the rpk_ prefix", () => {
  assert.equal(isRollyPayApiKeyInput("rpk_test_key"), true);
  assert.equal(isRollyPayApiKeyInput("rpk_live_key"), true);
  assert.equal(isRollyPayApiKeyInput(""), true);
  assert.equal(isRollyPayApiKeyInput("rpk_"), false);
  assert.equal(isRollyPayApiKeyInput("opaque_key-123"), true);
  assert.equal(isRollyPayApiKeyInput("key\x00test"), false);
  assert.equal(isRollyPayApiKeyInput("rpk_key with space"), false);
  assert.equal(isRollyPayApiKeyInput(`rpk_${"x".repeat(4093)}`), false);
  assert.equal(isRollyPayApiKeyInput("rpk_ключ"), false);
});

test("RollyPay webhook signing secret stays opaque ASCII without whitespace", () => {
  assert.equal(isRollyPayWebhookSecretInput("signing_secret"), true);
  assert.equal(isRollyPayWebhookSecretInput(""), true);
  assert.equal(isRollyPayWebhookSecretInput("   "), false);
  assert.equal(isRollyPayWebhookSecretInput("secret with space"), false);
  assert.equal(isRollyPayWebhookSecretInput("секрет"), false);
});

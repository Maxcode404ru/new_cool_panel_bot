import assert from "node:assert/strict";
import test from "node:test";
import { isRollyPayApiKeyInput, isRollyPayWebhookSecretInput } from "./admin-rollypay.ts";

test("RollyPay API key requires the rpk_ prefix and safe ASCII characters", () => {
  assert.equal(isRollyPayApiKeyInput("rpk_test_key"), true);
  assert.equal(isRollyPayApiKeyInput("rpk_live_key"), true);
  assert.equal(isRollyPayApiKeyInput(""), true);
  assert.equal(isRollyPayApiKeyInput("rpk_"), false);
  assert.equal(isRollyPayApiKeyInput("wrong_prefix"), false);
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

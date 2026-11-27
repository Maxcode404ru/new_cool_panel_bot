import assert from "node:assert/strict";
import test from "node:test";
import { isCisPayApiKeyInput, isCisPayMerchantIdInput } from "./admin-cispay.ts";

test("cisPay merchant ID accepts a UUID or an empty clearing value", () => {
  assert.equal(isCisPayMerchantIdInput("7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6"), true);
  assert.equal(isCisPayMerchantIdInput(""), true);
  assert.equal(isCisPayMerchantIdInput("not-a-uuid"), false);
});

test("cisPay API key requires its provider prefix and safe ASCII characters", () => {
  assert.equal(isCisPayApiKeyInput("cis_sec_test-key"), true);
  assert.equal(isCisPayApiKeyInput(""), true);
  assert.equal(isCisPayApiKeyInput("wrong_prefix"), false);
  assert.equal(isCisPayApiKeyInput("cis_sec_key with space"), false);
  assert.equal(isCisPayApiKeyInput(`cis_sec_${"x".repeat(4090)}`), false);
  assert.equal(isCisPayApiKeyInput("cis_sec_ключ"), false);
});

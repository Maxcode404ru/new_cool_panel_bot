import assert from "node:assert/strict";
import test from "node:test";
import { resolveAdminAuthProviderUpdateError } from "./admin-auth-provider-errors.ts";

const messages = {
  update_error: "generic",
  configuration_error_encryption_key_missing: "missing",
  configuration_error_encryption_key_invalid: "invalid",
};

test("maps a missing provider encryption key to the localized actionable message", () => {
  assert.equal(
    resolveAdminAuthProviderUpdateError(
      "configuration_error: auth_provider_encryption_key_missing",
      messages,
    ),
    "missing",
  );
});

test("maps an invalid provider encryption key to the localized actionable message", () => {
  assert.equal(
    resolveAdminAuthProviderUpdateError(
      "configuration_error: auth_provider_encryption_key_invalid",
      messages,
    ),
    "invalid",
  );
});

test("keeps unknown provider update errors on the generic fallback", () => {
  assert.equal(resolveAdminAuthProviderUpdateError("update_failed", messages), "generic");
});

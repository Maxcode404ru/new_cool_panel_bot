import assert from "node:assert/strict";
import test from "node:test";
import { profileExistsSupportRequiredProvider } from "./integration-errors.ts";
import { EXTERNAL_AUTH_PROVIDERS, PROFILE_EXISTS_SUPPORT_REQUIRED_CODES } from "./provider-constants.ts";

test("recognizes profile conflict support codes for every external provider", () => {
  for (const provider of EXTERNAL_AUTH_PROVIDERS) {
    assert.equal(
      profileExistsSupportRequiredProvider(PROFILE_EXISTS_SUPPORT_REQUIRED_CODES[provider]),
      provider,
    );
  }
});

test("ignores unknown and non-string integration error details", () => {
  assert.equal(profileExistsSupportRequiredProvider("provider_identity_conflict_support_required"), null);
  assert.equal(profileExistsSupportRequiredProvider({ detail: "google_profile_exists_support_required" }), null);
  assert.equal(profileExistsSupportRequiredProvider(null), null);
});

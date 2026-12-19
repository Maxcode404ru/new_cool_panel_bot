import assert from "node:assert/strict";
import test from "node:test";
import { resolveAdminSettingsError, safeAdminErrorDetail } from "./admin-settings-errors.ts";

const messages = {
  fallback: "fallback",
  validation: "validation",
  notFound: "not found",
  conflict: "conflict",
  unavailable: "unavailable",
  details: { invalid_template: "template" },
};

test("uses the localized message for a known validation detail", () => {
  assert.equal(resolveAdminSettingsError(422, "invalid_template", messages), "template");
});

test("maps unsupported response statuses to their user-facing categories", () => {
  assert.equal(resolveAdminSettingsError(422, "unknown", messages), "validation");
  assert.equal(resolveAdminSettingsError(404, "unknown", messages), "not found");
  assert.equal(resolveAdminSettingsError(409, "unknown", messages), "conflict");
  assert.equal(resolveAdminSettingsError(503, "unknown", messages), "unavailable");
});

test("does not render an arbitrary backend detail", () => {
  assert.equal(resolveAdminSettingsError(500, "secret-value", messages), "fallback");
});

test("allows only known non-sensitive backend error details", () => {
  assert.equal(safeAdminErrorDetail("invalid_s3_url"), "invalid_s3_url");
  assert.equal(safeAdminErrorDetail("remnawave_api_key_required"), "remnawave_api_key_required");
  assert.equal(safeAdminErrorDetail("invalid_cispay_api_key"), "invalid_cispay_api_key");
  assert.equal(safeAdminErrorDetail("invalid_rollypay_api_key"), "invalid_rollypay_api_key");
  assert.equal(safeAdminErrorDetail("invalid_rollypay_webhook_secret"), "invalid_rollypay_webhook_secret");
  assert.equal(safeAdminErrorDetail("rollypay_uses_api_key"), "rollypay_uses_api_key");
  assert.equal(safeAdminErrorDetail("secret-value"), undefined);
});

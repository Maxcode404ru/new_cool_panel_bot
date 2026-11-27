import assert from "node:assert/strict";
import test from "node:test";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "./write-only-fields.ts";

test("omits an untouched write-only field from a partial update", () => {
  const payload: Record<string, unknown> = {};
  addTouchedWriteOnlyField(payload, "api_key", "do-not-retain", false);
  assert.deepEqual(payload, {});
});

test("preserves an explicit empty write-only value for clearing", () => {
  const payload: Record<string, unknown> = {};
  addTouchedWriteOnlyField(payload, "api_key", "", true);
  assert.deepEqual(payload, { api_key: "" });
});

test("removes write-only values from nested API response data", () => {
  assert.deepEqual(
    stripWriteOnlyFields({ api_key: "secret", api_key_configured: true, nested: [{ client_secret: "secret" }] }),
    { api_key_configured: true, nested: [{}] },
  );
});

test("strips every Moxin secret while retaining configured flags and shop ID", () => {
  assert.deepEqual(stripWriteOnlyFields({ shop_id: 17, public_key: "test-pk", api_key: "test-sk", webhook_secret: "test-secret",
    public_key_configured: true, api_key_configured: true, webhook_secret_configured: true }),
  { shop_id: 17, public_key_configured: true, api_key_configured: true, webhook_secret_configured: true });
});

test("Moxin secret edits preserve untouched values and explicitly clear touched values", () => {
  const payload: Record<string, unknown> = {};
  for (const key of ["public_key", "api_key", "webhook_secret"]) {
    addTouchedWriteOnlyField(payload, key, "", false);
  }
  assert.deepEqual(payload, {});
  for (const key of ["public_key", "api_key", "webhook_secret"]) {
    addTouchedWriteOnlyField(payload, key, "", true);
  }
  assert.deepEqual(payload, { public_key: "", api_key: "", webhook_secret: "" });
});

test("strips the Moxin cash key while keeping its configured flag and auth mode", () => {
  assert.deepEqual(stripWriteOnlyFields({ cash_key: "dg_live_test", cash_key_configured: true, auth_mode: "cash", ready: true }),
    { cash_key_configured: true, auth_mode: "cash", ready: true });
});

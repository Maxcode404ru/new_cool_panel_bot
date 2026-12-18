import assert from "node:assert/strict";
import test from "node:test";
import { sanitizeNextPath } from "./navigation.ts";

test("sanitizeNextPath keeps an internal path and query", () => {
  assert.equal(sanitizeNextPath("/support?ticket=42"), "/support?ticket=42");
  assert.equal(
    sanitizeNextPath("/subscription/manage?plan_id=10&period_id=102"),
    "/subscription/manage?plan_id=10&period_id=102",
  );
});

test("sanitizeNextPath rejects absolute, protocol-relative and dot-normalized redirects", () => {
  for (const value of [
    "https://evil.example/",
    "//evil.example/",
    "/..//evil.example/",
    "/.//evil.example/",
    "/a/..//evil.example/",
    "/\\evil.example/",
  ]) {
    assert.equal(sanitizeNextPath(value), "/dashboard", `rejects ${JSON.stringify(value)}`);
  }
});

test("sanitizeNextPath bounds unusually long destinations", () => {
  const allowed = `/support?q=${"a".repeat(512 - "/support?q=".length)}`;
  assert.equal(allowed.length, 512);
  assert.equal(sanitizeNextPath(allowed), allowed);
  assert.equal(sanitizeNextPath(`${allowed}a`), "/dashboard");
});

test("sanitizeNextPath does not loop through the login entry point", () => {
  assert.equal(sanitizeNextPath("/login?next=/support"), "/dashboard");
});

test("sanitizeNextPath falls back for missing or malformed values", () => {
  assert.equal(sanitizeNextPath(undefined), "/dashboard");
  assert.equal(sanitizeNextPath("not-a-path"), "/dashboard");
});

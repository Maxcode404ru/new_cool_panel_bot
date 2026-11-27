import assert from "node:assert/strict";
import test from "node:test";
import { sanitizeNextPath } from "./navigation.ts";

test("sanitizeNextPath keeps an internal path and query", () => {
  assert.equal(sanitizeNextPath("/support?ticket=42"), "/support?ticket=42");
});

test("sanitizeNextPath rejects absolute and protocol-relative redirects", () => {
  assert.equal(sanitizeNextPath("https://evil.example/"), "/dashboard");
  assert.equal(sanitizeNextPath("//evil.example/"), "/dashboard");
});

test("sanitizeNextPath does not loop through the login entry point", () => {
  assert.equal(sanitizeNextPath("/login?next=/support"), "/dashboard");
});

test("sanitizeNextPath falls back for missing or malformed values", () => {
  assert.equal(sanitizeNextPath(undefined), "/dashboard");
  assert.equal(sanitizeNextPath("not-a-path"), "/dashboard");
});

import assert from "node:assert/strict";
import test from "node:test";
import { parsePositiveIntegerId } from "./route-params.ts";

test("accepts only canonical positive integer IDs", () => {
  assert.equal(parsePositiveIntegerId("1"), 1);
  assert.equal(parsePositiveIntegerId("42"), 42);
  assert.equal(parsePositiveIntegerId("2147483647"), 2147483647);
});

test("rejects dotted, padded, encoded and malformed IDs", () => {
  for (const value of ["1.", "1.0", "01", "0", "-1", "+1", "1e2", " 1", "1 ", "abc", "", null, undefined, "2147483648", "1%2E", "١"]) {
    assert.equal(parsePositiveIntegerId(value), null, `rejects ${JSON.stringify(value)}`);
  }
});

import assert from "node:assert/strict";
import test from "node:test";
import { parseDecimalInRange, parseIntegerInRange } from "./admin-commerce-settings.ts";

test("parseIntegerInRange accepts only non-empty integers inside the contract range", () => {
  assert.equal(parseIntegerInRange("0", 0, 100), 0);
  assert.equal(parseIntegerInRange("100", 0, 100), 100);
  assert.equal(parseIntegerInRange("", 0, 100), null);
  assert.equal(parseIntegerInRange("1.5", 0, 100), null);
  assert.equal(parseIntegerInRange("101", 0, 100), null);
});

test("parseDecimalInRange enforces bounds and decimal precision", () => {
  assert.equal(parseDecimalInRange("10.00", 0, 100, 2), 10);
  assert.equal(parseDecimalInRange("0", 0, 100, 2), 0);
  assert.equal(parseDecimalInRange("10.001", 0, 100, 2), null);
  assert.equal(parseDecimalInRange("100.01", 0, 100, 2), null);
  assert.equal(parseDecimalInRange("", 0, 100, 2), null);
});

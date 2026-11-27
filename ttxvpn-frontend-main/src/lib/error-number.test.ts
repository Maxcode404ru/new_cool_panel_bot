import assert from "node:assert/strict";
import test from "node:test";
import { messageWithErrorNumber, normalizeErrorNumber } from "./error-number.ts";

test("normalizes only stable E#### error numbers", () => {
  assert.equal(normalizeErrorNumber("E1001"), "E1001");
  assert.equal(normalizeErrorNumber(" E6002 "), "E6002");
  assert.equal(normalizeErrorNumber("e1001"), null);
  assert.equal(normalizeErrorNumber("E100"), null);
  assert.equal(normalizeErrorNumber("E10011"), null);
  assert.equal(normalizeErrorNumber(null), null);
  assert.equal(normalizeErrorNumber(1001), null);
});

test("keeps the localized message unchanged when the number is missing or invalid", () => {
  assert.equal(messageWithErrorNumber("Не удалось выполнить действие", undefined), "Не удалось выполнить действие");
  assert.equal(messageWithErrorNumber("Failed", "invalid"), "Failed");
  assert.equal(messageWithErrorNumber("Failed", "E9004"), "Failed (E9004)");
});

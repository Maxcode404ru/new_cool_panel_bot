import test from "node:test";
import assert from "node:assert/strict";
import { planDisplayName } from "./plan-name.ts";

test("planDisplayName replaces only a leading emoji when an icon exists", () => {
  assert.equal(planDisplayName("❤️ STANDARD", true), "STANDARD");
  assert.equal(planDisplayName("🚀 Premium", true), "Premium");
  assert.equal(planDisplayName("STANDARD ❤️", true), "STANDARD ❤️");
  assert.equal(planDisplayName("❤️ STANDARD", false), "❤️ STANDARD");
  assert.equal(planDisplayName("❤️", true), "❤️");
});

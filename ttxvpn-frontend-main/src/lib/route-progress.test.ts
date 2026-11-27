import assert from "node:assert/strict";
import test from "node:test";
import { shouldStartRouteProgress } from "./route-progress.ts";

const current = "https://vpn.twentur.com/support?ticket=5";

test("shouldStartRouteProgress starts for another path or query", () => {
  assert.equal(shouldStartRouteProgress("/dashboard", current), true);
  assert.equal(shouldStartRouteProgress("/support?ticket=6", current), true);
  assert.equal(shouldStartRouteProgress("/support", current), true);
});

test("shouldStartRouteProgress skips a link to the current path and query", () => {
  assert.equal(shouldStartRouteProgress("/support?ticket=5", current), false);
  assert.equal(shouldStartRouteProgress("/dashboard", "https://vpn.twentur.com/dashboard"), false);
  assert.equal(shouldStartRouteProgress("/dashboard?", "https://vpn.twentur.com/dashboard"), false);
});

test("shouldStartRouteProgress skips hash-only changes", () => {
  assert.equal(shouldStartRouteProgress("/support?ticket=5#reply", current), false);
});

test("shouldStartRouteProgress ignores external, protocol-relative and missing links", () => {
  assert.equal(shouldStartRouteProgress("https://example.com/", current), false);
  assert.equal(shouldStartRouteProgress("//example.com/", current), false);
  assert.equal(shouldStartRouteProgress("/\\example.com/", current), false);
  assert.equal(shouldStartRouteProgress("#reply", current), false);
  assert.equal(shouldStartRouteProgress(null, current), false);
});

import test from "node:test";
import assert from "node:assert/strict";
import { paymentCheckDelaySeconds } from "./payment-check-delay.ts";

test("payment checks wait for backend cooldown and HTTP rate-limit timing", () => {
  assert.equal(paymentCheckDelaySeconds(200, { status: "cooldown", retry_after: 45 }, null), 45);
  assert.equal(paymentCheckDelaySeconds(200, { status: "cooldown", retry_after: 1.5 }, null), 2);
  assert.equal(paymentCheckDelaySeconds(429, {}, "120"), 120);
});

test("pending checks and malformed cooldowns use the normal polling interval", () => {
  assert.equal(paymentCheckDelaySeconds(200, { status: "pending" }, null), 5);
  assert.equal(paymentCheckDelaySeconds(200, { status: "cooldown", retry_after: -1 }, null), 5);
  assert.equal(paymentCheckDelaySeconds(429, null, "invalid"), 5);
});

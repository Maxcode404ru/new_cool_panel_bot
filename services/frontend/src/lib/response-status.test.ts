import assert from "node:assert/strict";
import test from "node:test";
import {
  isRateLimitedResponse,
  parseRetryAfterSeconds,
  retryAfterHeaders,
} from "./response-status.ts";

test("isRateLimitedResponse identifies HTTP 429 without classifying other responses", () => {
  assert.equal(isRateLimitedResponse(new Response(null, { status: 429 })), true);
  assert.equal(isRateLimitedResponse(new Response(null, { status: 200 })), false);
  assert.equal(isRateLimitedResponse(new Response(null, { status: 400 })), false);
  assert.equal(isRateLimitedResponse(new Response(null, { status: 503 })), false);
});

test("parseRetryAfterSeconds reads delta seconds and clamps them to a bounded wait", () => {
  assert.equal(parseRetryAfterSeconds("120"), 120);
  assert.equal(parseRetryAfterSeconds(" 45 "), 45);
  assert.equal(parseRetryAfterSeconds("0"), 1);
  assert.equal(parseRetryAfterSeconds("999999"), 3600);
});

test("parseRetryAfterSeconds converts an HTTP date relative to the current time", () => {
  const now = Date.parse("Tue, 15 Sep 2026 20:00:00 GMT");
  assert.equal(parseRetryAfterSeconds("Tue, 15 Sep 2026 20:01:30 GMT", now), 90);
  assert.equal(parseRetryAfterSeconds("Tue, 15 Sep 2026 19:59:00 GMT", now), 1);
});

test("parseRetryAfterSeconds rejects missing and malformed values", () => {
  assert.equal(parseRetryAfterSeconds(null), null);
  assert.equal(parseRetryAfterSeconds(undefined), null);
  assert.equal(parseRetryAfterSeconds(""), null);
  assert.equal(parseRetryAfterSeconds("1.5"), null);
  assert.equal(parseRetryAfterSeconds("-5"), null);
  assert.equal(parseRetryAfterSeconds("soon"), null);
  assert.equal(parseRetryAfterSeconds("not a date GMT"), null);
});

test("retryAfterHeaders forwards a known wait and omits the header otherwise", () => {
  assert.deepEqual(retryAfterHeaders(45), { "Retry-After": "45" });
  assert.equal(retryAfterHeaders(null), undefined);
  assert.equal(retryAfterHeaders(undefined), undefined);
});

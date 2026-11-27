import assert from "node:assert/strict";
import test from "node:test";
import {
  getTurnstileChallenge,
  isTurnstileRequiredPayload,
  shouldSkipTelegramMiniAppChallenge,
} from "./turnstile.ts";

test("reads a backend Turnstile challenge from a direct error payload", () => {
  const payload = {
    detail: "turnstile_required",
    captcha_required: true,
    captcha_challenge: "signed-challenge",
  };

  assert.equal(getTurnstileChallenge(payload), "signed-challenge");
  assert.equal(isTurnstileRequiredPayload(payload), true);
});

test("reads a challenge preserved inside a proxy detail field", () => {
  assert.equal(
    getTurnstileChallenge({
      error: "request_failed",
      detail: {
        detail: "rate_limit_exceeded",
        captcha_required: true,
        captcha_challenge: "nested-challenge",
      },
    }),
    "nested-challenge",
  );
});

test("does not classify ordinary rate-limit responses as Turnstile challenges", () => {
  const payload = { detail: "rate_limit_exceeded", retry_after: 30 };
  assert.equal(getTurnstileChallenge(payload), null);
  assert.equal(isTurnstileRequiredPayload(payload), false);
});

test("Telegram MiniApp setting skips only always challenges", () => {
  assert.equal(shouldSkipTelegramMiniAppChallenge("security", false), true);
  assert.equal(shouldSkipTelegramMiniAppChallenge("security", undefined), true);
  assert.equal(shouldSkipTelegramMiniAppChallenge("rate_limit", false), false);
  assert.equal(shouldSkipTelegramMiniAppChallenge("rate_limit", undefined), false);
  assert.equal(shouldSkipTelegramMiniAppChallenge("security", true), false);
});

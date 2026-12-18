import assert from "node:assert/strict";
import test from "node:test";
import {
  formatTelegramLoginCodeCountdown,
  isTelegramLoginCodeActive,
  LOGIN_CODE_EXPIRY_GRACE_MS,
  LOGIN_CODE_POLL_INTERVAL_MS,
  normalizeTelegramLoginCodeStatus,
  shouldRequestTelegramLoginCode,
  telegramLoginCodeFocusAction,
  telegramLoginCodePollDelayMs,
  telegramLoginCodeRefreshAction,
  telegramLoginCodeRefreshDelayMs,
} from "./telegram-login-code.ts";

const NOW = 1_800_000_000_000;

test("requests a code only when enabled without an active code, loading or retry wait", () => {
  const base = {
    enabled: true,
    hasActiveCode: false,
    loading: false,
    retryAt: null,
    now: NOW,
  };
  assert.equal(shouldRequestTelegramLoginCode(base), true);
  assert.equal(shouldRequestTelegramLoginCode({ ...base, enabled: false }), false);
  assert.equal(
    shouldRequestTelegramLoginCode({
      ...base,
      hasActiveCode: isTelegramLoginCodeActive("AB12CD34", NOW + 60_000, NOW),
    }),
    false,
  );
  assert.equal(shouldRequestTelegramLoginCode({ ...base, loading: true }), false);
  assert.equal(shouldRequestTelegramLoginCode({ ...base, retryAt: NOW + 30_000 }), false);
  assert.equal(shouldRequestTelegramLoginCode({ ...base, retryAt: NOW - 1 }), true);
});

test("polls on focus only while visible with a token and an unexpired code", () => {
  const base = {
    visible: true,
    hasPollToken: true,
    phase: "ready" as const,
    expiresAt: NOW + 60_000,
    retryAt: null,
    now: NOW,
  };
  assert.equal(telegramLoginCodeFocusAction(base), "poll");
  assert.equal(telegramLoginCodeFocusAction({ ...base, expiresAt: NOW }), "expire");
  assert.equal(telegramLoginCodeFocusAction({ ...base, expiresAt: NOW - 1 }), "expire");
  assert.equal(telegramLoginCodeFocusAction({ ...base, visible: false }), "none");
  assert.equal(telegramLoginCodeFocusAction({ ...base, hasPollToken: false }), "none");
  assert.equal(telegramLoginCodeFocusAction({ ...base, phase: "loading" }), "none");
  assert.equal(telegramLoginCodeFocusAction({ ...base, phase: "error" }), "none");
  assert.equal(telegramLoginCodeFocusAction({ ...base, retryAt: NOW + 30_000 }), "none");
  assert.equal(telegramLoginCodeFocusAction({ ...base, retryAt: NOW - 1 }), "poll");
});

test("waits for Retry-After before rotating an invalidated code", () => {
  assert.equal(telegramLoginCodeRefreshAction({ retryAt: null, now: NOW }), "request");
  assert.equal(telegramLoginCodeRefreshAction({ retryAt: NOW + 30_000, now: NOW }), "wait");
  assert.equal(telegramLoginCodeRefreshAction({ retryAt: NOW - 1, now: NOW }), "request");
});

test("honours Retry-After and caps the delay at code expiry", () => {
  assert.equal(
    telegramLoginCodePollDelayMs({ expiresAt: NOW + 60_000, now: NOW }),
    LOGIN_CODE_POLL_INTERVAL_MS,
  );
  assert.equal(
    telegramLoginCodePollDelayMs({ retryAfterSeconds: 30, expiresAt: NOW + 60_000, now: NOW }),
    30_000,
  );
  assert.equal(
    telegramLoginCodePollDelayMs({ retryAfterSeconds: 30, expiresAt: NOW + 5_000, now: NOW }),
    30_000,
  );
  assert.equal(
    telegramLoginCodePollDelayMs({ retryAfterSeconds: 30, expiresAt: NOW - 1, now: NOW }),
    30_000,
  );
});

test("rotates the code only after the active lifetime and a short poll grace", () => {
  assert.equal(telegramLoginCodeRefreshDelayMs({ expiresAt: null, now: NOW }), null);
  assert.equal(
    telegramLoginCodeRefreshDelayMs({ expiresAt: NOW + 60_000, now: NOW }),
    60_000 + LOGIN_CODE_EXPIRY_GRACE_MS,
  );
  assert.equal(
    telegramLoginCodeRefreshDelayMs({ expiresAt: NOW - 1_000, now: NOW }),
    LOGIN_CODE_EXPIRY_GRACE_MS - 1_000,
  );
  assert.equal(
    telegramLoginCodeRefreshDelayMs({
      expiresAt: NOW - LOGIN_CODE_EXPIRY_GRACE_MS - 1,
      now: NOW,
    }),
    0,
  );
  assert.equal(isTelegramLoginCodeActive("AB12CD34", NOW + 1, NOW), true);
  assert.equal(isTelegramLoginCodeActive("AB12CD34", NOW, NOW), false);
  assert.equal(isTelegramLoginCodeActive(null, NOW + 60_000, NOW), false);
});

test("normalizes known statuses and formats the countdown", () => {
  assert.equal(normalizeTelegramLoginCodeStatus("pending"), "pending");
  assert.equal(normalizeTelegramLoginCodeStatus("already_used"), "already_used");
  assert.equal(normalizeTelegramLoginCodeStatus("unknown"), null);
  assert.equal(formatTelegramLoginCodeCountdown(65), "1:05");
  assert.equal(formatTelegramLoginCodeCountdown(-1), "0:00");
});

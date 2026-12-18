import test from "node:test";
import assert from "node:assert/strict";
import { nextPaymentStatus, isTerminalPaymentStatus, paymentCreationRetrySeconds, invoiceRecreationSeconds, countdownSeconds, paymentLinkExpiresAt, formatCountdown } from "./payment-status.ts";

test("payment waits for backend confirmation and finalization", () => {
  let status = nextPaymentStatus("waiting", "pending");
  assert.equal(status, "waiting");
  status = nextPaymentStatus(status, "processing");
  assert.equal(status, "processing");
  for (const transient of ["cooldown", "error", "pending", undefined]) assert.equal(nextPaymentStatus(status, transient), "processing");
  assert.equal(nextPaymentStatus(status, "completed"), "approved");
  assert.equal(nextPaymentStatus(status, "failed"), "cancelled");
  assert.equal(nextPaymentStatus("waiting", "cancelled"), "cancelled");
  assert.equal(nextPaymentStatus(status, "cancelled"), "cancelled");
  assert.equal(nextPaymentStatus("waiting", "refunded"), "refunded");
  assert.equal(nextPaymentStatus("refunded", "processing"), "refunded");
});

test("all backend terminal payment statuses stop status polling", () => {
  for (const status of ["completed", "failed", "cancelled", "wrong_amount", "refunded"]) {
    assert.equal(isTerminalPaymentStatus(status), true);
  }
  for (const status of ["pending", "processing", "cooldown", "error", null]) {
    assert.equal(isTerminalPaymentStatus(status), false);
  }
});

test("temporary provider failures never mean cancellation; wrong amounts need support", () => {
  assert.equal(nextPaymentStatus("waiting", "error"), "waiting");
  assert.equal(nextPaymentStatus("waiting", "wrong_amount"), "attention");
  for (const terminal of ["approved", "cancelled", "attention", "refunded"] as const) {
    assert.equal(nextPaymentStatus(terminal, "pending"), terminal);
    assert.equal(nextPaymentStatus(terminal, "processing"), terminal);
  }
});

test("creation limit accepts actual timing from header, JSON or legacy cooldown", () => {
  assert.equal(paymentCreationRetrySeconds({ detail: "cooldown:47" }), 47);
  assert.equal(paymentCreationRetrySeconds({ detail: "cooldown:0" }), 1);
  assert.equal(paymentCreationRetrySeconds({ retry_after: 20.2 }), 21);
  assert.equal(paymentCreationRetrySeconds({ detail: "cooldown:47" }, "12"), 12);
  for (const detail of ["cooldown:-1", "secret cooldown:47", "cooldown:abc", {}, null]) assert.equal(paymentCreationRetrySeconds({ detail }), null);
  assert.equal(paymentCreationRetrySeconds({ retry_after: null }), null);
});

test("creation cooldown respects zero/configuration overrides and wall-clock countdown", () => {
  assert.equal(invoiceRecreationSeconds({}), 60);
  assert.equal(invoiceRecreationSeconds({ recreate_after_seconds: 0 }), 0);
  assert.equal(invoiceRecreationSeconds({ recreate_after_seconds: 90 }), 90);
  assert.equal(invoiceRecreationSeconds({ recreate_after_seconds: -2 }), 60);
  assert.equal(countdownSeconds(61000, 1500), 60);
  assert.equal(countdownSeconds(61000, 60500), 1);
  assert.equal(countdownSeconds(61000, 90000), 0);
});

test("payment link expiry needs an explicit offset and does not depend on the client time zone", () => {
  const utc = Date.UTC(2026, 8, 17, 15, 50);
  assert.equal(paymentLinkExpiresAt("2026-09-17T18:50:00+03:00"), utc);
  assert.equal(paymentLinkExpiresAt("2026-09-17T15:50:00Z"), utc);
  assert.equal(paymentLinkExpiresAt("2026-09-17T15:50:00.250000+00:00"), utc + 250);
  for (const value of [null, undefined, "", "2026-09-17T18:50:00", "2026-09-17", "soon", 1758124200000]) {
    assert.equal(paymentLinkExpiresAt(value), null);
  }
});

test("payment link countdown is formatted as m:ss or h:mm:ss", () => {
  assert.equal(formatCountdown(0), "0:00");
  assert.equal(formatCountdown(59.9), "0:59");
  assert.equal(formatCountdown(3599), "59:59");
  assert.equal(formatCountdown(3600), "1:00:00");
  assert.equal(formatCountdown(604800), "168:00:00");
});

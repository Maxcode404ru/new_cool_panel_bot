import assert from "node:assert/strict";
import test from "node:test";
import { isFinalReferralBindResult, isValidRefCode } from "./referral.ts";

test("referral bind final outcomes consume the cookie", () => {
  for (const reason of ["ok", "empty", "already_bound", "topup_locked", "not_found", "self_referral"]) {
    assert.equal(isFinalReferralBindResult({ success: reason === "ok", reason }), true, reason);
  }
  assert.equal(isFinalReferralBindResult({ success: false, reason: "temporary_failure" }), false);
  assert.equal(isFinalReferralBindResult({ success: false, reason: "" }), false);
});

test("referral codes keep the existing bounded URL-safe format", () => {
  assert.equal(isValidRefCode("ABCD1234"), true);
  assert.equal(isValidRefCode("spring_2026-x"), true);
  assert.equal(isValidRefCode(""), false);
  assert.equal(isValidRefCode(undefined), false);
  assert.equal(isValidRefCode("has space"), false);
  assert.equal(isValidRefCode("x".repeat(65)), false);
});

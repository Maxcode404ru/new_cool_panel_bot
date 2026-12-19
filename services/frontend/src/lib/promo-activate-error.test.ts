import assert from "node:assert/strict";
import test from "node:test";
import { promoActivateErrorKey } from "./promo-activate-error.ts";

test("a gift held for review gets its own temporary message", () => {
  assert.equal(promoActivateErrorKey(503, "gift_review_required"), "gift_review_required");
  assert.equal(promoActivateErrorKey(500, "gift_review_required"), "generic_error");
  assert.equal(promoActivateErrorKey(503, "plan_unavailable"), "generic_error");
});

test("a concurrently changed account keeps the retry message", () => {
  assert.equal(promoActivateErrorKey(409, "account_changed_retry"), "account_changed_retry");
  assert.equal(promoActivateErrorKey(400, "account_changed_retry"), "generic_error");
});

test("other activation failures stay generic", () => {
  for (const [status, detail] of [[400, "gift_activation_failed"], [409, "gift_plan_missing"], [502, null], [503, undefined]] as const) {
    assert.equal(promoActivateErrorKey(status, detail), "generic_error");
  }
});

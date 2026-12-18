import assert from "node:assert/strict";
import test from "node:test";
import {
  balanceRefundLabelKey,
  isBalanceHistoryCredit,
  isBalanceRefundProvider,
} from "./balance-history-display.ts";

test("recognizes Stars and gift refunds without a provider invoice link", () => {
  assert.equal(isBalanceRefundProvider("stars_refund"), true);
  assert.equal(isBalanceRefundProvider("gift_refund"), true);
  assert.equal(isBalanceRefundProvider("stars"), false);
  assert.equal(isBalanceRefundProvider(null), false);
  assert.equal(balanceRefundLabelKey("stars_refund"), "stars_refund_label");
  assert.equal(balanceRefundLabelKey("gift_refund"), "gift_refund_label");
  assert.equal(balanceRefundLabelKey("unknown_provider"), null);
  for (const provider of ["toString", "constructor", "__proto__"]) {
    assert.equal(isBalanceRefundProvider(provider), false);
    assert.equal(balanceRefundLabelKey(provider), null);
  }
});

test("prefixes positive returns and existing balance credits with a plus sign", () => {
  assert.equal(isBalanceHistoryCredit({ provider: "stars_refund", history_source: null }), true);
  assert.equal(isBalanceHistoryCredit({ provider: "gift_refund", history_source: null }), true);
  assert.equal(isBalanceHistoryCredit({ provider: "balance", history_source: "support" }), true);
  assert.equal(isBalanceHistoryCredit({ provider: "stars", history_source: null }), false);
  assert.equal(isBalanceHistoryCredit({ provider: "unknown", history_source: null }), false);
});

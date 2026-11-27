import assert from "node:assert/strict";
import test from "node:test";
import { formatBalanceHistoryAmount } from "./balance-history-amount.ts";

test("chargeback refund keeps the negative RUB amount from the backend", () => {
  assert.equal(formatBalanceHistoryAmount({ amount: "-300.00" }, "ru"), "-300.00 ₽");
  assert.equal(formatBalanceHistoryAmount({ amount: "-300.00", usd_amount: null }, "en"), "-300.00 ₽");
});

test("regular payments keep the unsigned RUB amount", () => {
  assert.equal(formatBalanceHistoryAmount({ amount: "300.00" }, "ru"), "300.00 ₽");
});

test("USD payments show the dollar amount with the stored rate in Russian", () => {
  assert.equal(formatBalanceHistoryAmount({ amount: "950.00", usd_amount: "10", usd_rub_rate_at_payment: "95" }, "ru"), "$10.00 (95.00 ₽/$)");
  assert.equal(formatBalanceHistoryAmount({ amount: "950.00", usd_amount: "10", usd_rub_rate_at_payment: "95" }, "en"), "$10.00");
});

test("refunded USD payments carry the sign of the backend amount", () => {
  assert.equal(formatBalanceHistoryAmount({ amount: "-950.00", usd_amount: "10", usd_rub_rate_at_payment: "95" }, "en"), "-$10.00");
  assert.equal(formatBalanceHistoryAmount({ amount: "-950.00", usd_amount: "-10", usd_rub_rate_at_payment: "95" }, "ru"), "-$10.00 (95.00 ₽/$)");
});

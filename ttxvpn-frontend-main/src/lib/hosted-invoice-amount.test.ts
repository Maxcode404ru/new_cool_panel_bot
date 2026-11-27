import assert from "node:assert/strict";
import test from "node:test";
import { hostedInvoiceAmount } from "./hosted-invoice-amount.ts";

test("hostedInvoiceAmount formats RUB and defaults a missing currency to RUB", () => {
  assert.equal(hostedInvoiceAmount("1025.50", "RUB"), "1025.50 ₽");
  assert.equal(hostedInvoiceAmount(99, null), "99.00 ₽");
});

test("hostedInvoiceAmount keeps the payer decimal for a crypto or USD invoice", () => {
  assert.equal(hostedInvoiceAmount("12.34560000", "usdt"), "12.3456 USDT");
  assert.equal(hostedInvoiceAmount("5.00000000", "TON"), "5 TON");
  assert.equal(hostedInvoiceAmount("5.25", "USD"), "5.25 USD");
});

test("hostedInvoiceAmount shows nothing for unknown or malformed values", () => {
  assert.equal(hostedInvoiceAmount(null, "USDT"), null);
  assert.equal(hostedInvoiceAmount("abc", "RUB"), null);
  assert.equal(hostedInvoiceAmount("0", "RUB"), null);
  assert.equal(hostedInvoiceAmount("1.5", "<script>"), null);
});

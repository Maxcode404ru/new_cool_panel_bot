import test from "node:test";
import assert from "node:assert/strict";
import { ownerPaymentDetail } from "./payment-response.ts";

test("owner payment details keep the provider link only while pending", () => {
  const url = "https://pay.example.com/invoice/1";
  assert.equal(ownerPaymentDetail({ id: 1, status: "pending", payment_url: url }).payment_url, url);
  for (const status of ["processing", "completed", "failed", "cancelled", "wrong_amount"]) {
    assert.equal(ownerPaymentDetail({ id: 1, status, payment_url: url }).payment_url, null);
  }
});

test("owner payment details drop missing and unsafe provider links", () => {
  assert.equal(ownerPaymentDetail({ id: 1, status: "pending" }).payment_url, null);
  for (const payment_url of [null, "", "http://pay.example.com/1", "javascript:alert(1)"]) {
    assert.equal(ownerPaymentDetail({ id: 1, status: "pending", payment_url }).payment_url, null);
  }
  assert.deepEqual(ownerPaymentDetail({ id: 7, status: "completed", qr_data: null }), { id: 7, status: "completed", qr_data: null, payment_url: null });
});

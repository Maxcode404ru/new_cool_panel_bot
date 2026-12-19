import test from "node:test";
import assert from "node:assert/strict";
import { claimProviderPayment, PAYMENT_PROVIDER_LINKS_STORAGE_KEY, providerPaymentUrl, rememberProviderPayment, shouldOpenProviderPage } from "./payment-provider-link.ts";

const A = "48eeba56-3747-4b20-9028-4d6adda784eb";
const B = "0b6f1c2a-9d3e-4f5a-8b7c-1d2e3f4a5b6c";

function paymentUuid(index: number) {
  return `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`;
}

function memoryStorage(initial: Record<string, string> = {}) {
  const values = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); },
  };
}

test("provider page opens only for an unpaid invoice with a live link", () => {
  assert.equal(shouldOpenProviderPage("waiting", false), true);
  assert.equal(shouldOpenProviderPage("waiting", true), false);
  for (const status of ["processing", "approved", "cancelled", "attention", "refunded"] as const) {
    assert.equal(shouldOpenProviderPage(status, false), false);
  }
});

test("only plain HTTPS provider links are accepted", () => {
  assert.equal(providerPaymentUrl("https://pay.example.com/i/1?x=1"), "https://pay.example.com/i/1?x=1");
  for (const value of ["http://pay.example.com", "javascript:alert(1)", "https://u:p@pay.example.com", "", null, 1, "not a url"]) {
    assert.equal(providerPaymentUrl(value), null);
  }
});

test("a created payment link auto-opens once and stays available for the button", () => {
  const storage = memoryStorage();
  rememberProviderPayment(storage, A.toUpperCase(), "https://pay.example.com/42");
  assert.deepEqual(claimProviderPayment(storage, A), { url: "https://pay.example.com/42", autoOpen: true });
  assert.deepEqual(claimProviderPayment(storage, A), { url: "https://pay.example.com/42", autoOpen: false });
  assert.deepEqual(claimProviderPayment(storage, B), { url: null, autoOpen: false });
});

test("unsafe or missing links and broken storage are ignored", () => {
  const storage = memoryStorage({ [PAYMENT_PROVIDER_LINKS_STORAGE_KEY]: "{broken" });
  rememberProviderPayment(storage, A, "http://pay.example.com/7");
  rememberProviderPayment(storage, "291", "https://pay.example.com/0");
  assert.deepEqual(claimProviderPayment(storage, A), { url: null, autoOpen: false });
  assert.deepEqual(claimProviderPayment(storage, "291"), { url: null, autoOpen: false });
  const tampered = memoryStorage({ [PAYMENT_PROVIDER_LINKS_STORAGE_KEY]: JSON.stringify({ [B]: { url: "javascript:alert(1)", open: true }, 291: { url: "https://pay.example.com/291", open: true } }) });
  assert.deepEqual(claimProviderPayment(tampered, B), { url: null, autoOpen: false });
  assert.deepEqual(claimProviderPayment(tampered, "291"), { url: null, autoOpen: false });
  const throwing = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
  rememberProviderPayment(throwing, A, "https://pay.example.com/9");
  assert.deepEqual(claimProviderPayment(throwing, A), { url: null, autoOpen: false });
});

test("stored links are bounded to the most recent payments", () => {
  const storage = memoryStorage();
  for (let id = 1; id <= 25; id++) rememberProviderPayment(storage, paymentUuid(id), `https://pay.example.com/${id}`);
  assert.equal(claimProviderPayment(storage, paymentUuid(5)).url, null);
  assert.equal(claimProviderPayment(storage, paymentUuid(6)).url, "https://pay.example.com/6");
  assert.equal(claimProviderPayment(storage, paymentUuid(25)).url, "https://pay.example.com/25");
});

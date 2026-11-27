import test from "node:test";
import assert from "node:assert/strict";
import { parseMoxinShopId, parseMoxinPaymentTimeout, isMoxinConfigured } from "./admin-moxin.ts";

test("Moxin Shop ID accepts the contract range and explicit clearing", () => {
  assert.equal(parseMoxinShopId(""), null);
  assert.equal(parseMoxinShopId(" 17 "), 17);
  assert.equal(parseMoxinShopId("2147483647"), 2147483647);
  for (const value of ["0", "-1", "1.5", "1e3", "2147483648", "abc"]) assert.equal(parseMoxinShopId(value), undefined);
});

test("Moxin readiness requires Shop ID and all three configured flags", () => {
  const ready = { shop_id: 17, public_key_configured: true, api_key_configured: true, webhook_secret_configured: true };
  assert.equal(isMoxinConfigured(ready), true);
  assert.equal(isMoxinConfigured({ ...ready, shop_id: null }), false);
  for (const key of ["public_key_configured", "api_key_configured", "webhook_secret_configured"]) {
    assert.equal(isMoxinConfigured({ ...ready, [key]: false }), false);
  }
});

test("Moxin readiness follows backend ready, including cash mode without account keys", () => {
  const cash = { ready: true, shop_id: 17, public_key_configured: false, api_key_configured: false, webhook_secret_configured: true };
  assert.equal(isMoxinConfigured(cash), true);
  const full = { ...cash, ready: false, public_key_configured: true, api_key_configured: true };
  assert.equal(isMoxinConfigured(full), false);
  assert.equal(isMoxinConfigured({ ...full, ready: null }), true);
});

test("Moxin payment timeout accepts 5–10080 minutes and empty as reset to default", () => {
  assert.equal(parseMoxinPaymentTimeout(""), null);
  assert.equal(parseMoxinPaymentTimeout(" 5 "), 5);
  assert.equal(parseMoxinPaymentTimeout("60"), 60);
  assert.equal(parseMoxinPaymentTimeout("10080"), 10080);
  for (const value of ["4", "0", "10081", "-5", "1.5", "1e3", "abc"]) assert.equal(parseMoxinPaymentTimeout(value), undefined);
});

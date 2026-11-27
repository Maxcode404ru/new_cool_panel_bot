import assert from "node:assert/strict";
import test from "node:test";
import {
  buildBackendForwardingHeaders,
  getRequestForwardingContext,
  normalizeIpAddress,
} from "./request-forwarding.ts";

test("getRequestForwardingContext takes the sanitized first client IP and public context", () => {
  const request = new Request("http://frontend:3000/api/health", {
    headers: {
      "x-forwarded-for": "203.0.113.7, 10.0.0.2",
      "x-real-ip": "198.51.100.8",
      "x-forwarded-proto": "https, http",
      "x-forwarded-host": "vpn-dev.twentur.net, frontend:3000",
    },
  });

  assert.deepEqual(getRequestForwardingContext(request), {
    clientIp: "203.0.113.7",
    proto: "https",
    host: "vpn-dev.twentur.net",
  });
});

test("getRequestForwardingContext falls back to X-Real-IP and rejects invalid IPs", () => {
  const request = new Request("http://frontend:3000/api/health", {
    headers: { "x-forwarded-for": "not-an-ip", "x-real-ip": "2001:db8::7" },
  });

  assert.equal(getRequestForwardingContext(request).clientIp, "2001:db8::7");
  assert.equal(normalizeIpAddress("999.1.1.1"), null);
  assert.equal(normalizeIpAddress("forged value"), null);
});

test("buildBackendForwardingHeaders only forwards internal request context", () => {
  const headers = buildBackendForwardingHeaders(new Headers({
    "x-twentur-client-ip": "198.51.100.14",
    "x-twentur-forwarded-proto": "https",
    "x-twentur-forwarded-host": "vpn.twentur.com",
    "x-forwarded-for": "192.0.2.99",
  }));

  assert.deepEqual(headers, {
    "X-Forwarded-For": "198.51.100.14",
    "X-Real-IP": "198.51.100.14",
    "X-Forwarded-Proto": "https",
    "X-Forwarded-Host": "vpn.twentur.com",
  });
});

test("buildBackendForwardingHeaders stays empty without a request context", () => {
  assert.deepEqual(buildBackendForwardingHeaders(new Headers()), {});
});

test("buildBackendForwardingHeaders forwards only the trusted UI marker", () => {
  const headers = buildBackendForwardingHeaders(new Headers({
    "x-twentur-ui-context": "1",
    "x-forwarded-for": "192.0.2.99",
  }));

  assert.deepEqual(headers, { "X-Twentur-UI-Context": "1" });
});

test("buildBackendForwardingHeaders forwards the trusted Telegram MiniApp context", () => {
  const headers = buildBackendForwardingHeaders(new Headers({
    "x-twentur-client-context": "telegram_mini_app",
  }));

  assert.deepEqual(headers, { "X-Twentur-Client-Context": "telegram_mini_app" });
});

test("buildBackendForwardingHeaders rejects arbitrary client context values", () => {
  const headers = buildBackendForwardingHeaders(new Headers({
    "x-twentur-client-context": "browser",
  }));

  assert.deepEqual(headers, {});
});

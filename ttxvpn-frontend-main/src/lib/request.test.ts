import assert from "node:assert/strict";
import test from "node:test";
import { isSecureRequest } from "./request.ts";

const originalSiteUrl = process.env.NEXT_PUBLIC_SITE_URL;

test.after(() => {
  if (originalSiteUrl === undefined) {
    delete process.env.NEXT_PUBLIC_SITE_URL;
  } else {
    process.env.NEXT_PUBLIC_SITE_URL = originalSiteUrl;
  }
});

test("isSecureRequest: forwarded HTTPS wins behind a reverse proxy", () => {
  process.env.NEXT_PUBLIC_SITE_URL = "http://localhost:3000";
  const request = new Request("http://127.0.0.1:3000/api/auth/telegram/webapp", {
    headers: { "x-forwarded-proto": "https" },
  });
  assert.equal(isSecureRequest(request), true);
});

test("isSecureRequest: forwarded HTTP keeps local HTTP cookies usable", () => {
  process.env.NEXT_PUBLIC_SITE_URL = "https://vpn.twentur.com";
  const request = new Request("https://vpn.twentur.com/api/auth/telegram/webapp", {
    headers: { "x-forwarded-proto": "http" },
  });
  assert.equal(isSecureRequest(request), false);
});

test("isSecureRequest: configured public HTTPS origin covers internal request URLs", () => {
  process.env.NEXT_PUBLIC_SITE_URL = "https://vpn-dev.twentur.net";
  const request = new Request("http://frontend:3000/api/auth/telegram/webapp");
  assert.equal(isSecureRequest(request), true);
});

test("isSecureRequest: direct HTTPS request is secure without proxy headers", () => {
  process.env.NEXT_PUBLIC_SITE_URL = "http://localhost:3000";
  const request = new Request("https://vpn.twentur.com/api/auth/telegram/webapp");
  assert.equal(isSecureRequest(request), true);
});

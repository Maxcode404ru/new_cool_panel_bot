import assert from "node:assert/strict";
import test from "node:test";
import { absoluteSiteUrl, getSiteUrl } from "./site-url.ts";

const original = process.env.NEXT_PUBLIC_SITE_URL;

function withSiteUrl(value: string | undefined, callback: () => void) {
  if (value === undefined) delete process.env.NEXT_PUBLIC_SITE_URL;
  else process.env.NEXT_PUBLIC_SITE_URL = value;
  try {
    callback();
  } finally {
    if (original === undefined) delete process.env.NEXT_PUBLIC_SITE_URL;
    else process.env.NEXT_PUBLIC_SITE_URL = original;
  }
}

test("getSiteUrl returns the configured origin without path or query", () => {
  withSiteUrl("https://vpn.example.com/some/path?x=1", () => {
    assert.equal(getSiteUrl(), "https://vpn.example.com");
  });
});

test("getSiteUrl falls back safely for absent or invalid configuration", () => {
  withSiteUrl(undefined, () => assert.equal(getSiteUrl(), "https://vpn.twentur.com"));
  withSiteUrl("not-a-url", () => assert.equal(getSiteUrl(), "https://vpn.twentur.com"));
});

test("absoluteSiteUrl joins paths to the canonical origin", () => {
  withSiteUrl("https://vpn.example.com", () => {
    assert.equal(absoluteSiteUrl("/pricing"), "https://vpn.example.com/pricing");
    assert.equal(absoluteSiteUrl("faq"), "https://vpn.example.com/faq");
  });
});

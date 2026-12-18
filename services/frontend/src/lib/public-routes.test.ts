import assert from "node:assert/strict";
import test from "node:test";
import { isPublicSeoPath } from "./public-routes.ts";

test("public SEO paths include the root and known public sections", () => {
  for (const path of ["/", "/pricing", "/features", "/locations", "/how-to-connect", "/guides/iphone", "/documents/terms", "/terms", "/privacy", "/information", "/about", "/contacts"]) {
    assert.equal(isPublicSeoPath(path), true, path);
  }
});

test("public SEO paths exclude auth-only FAQ/news and private or near-prefix routes", () => {
  for (const path of ["/login", "/dashboard", "/subscription", "/admin", "/api/cabinet", "/pricing-extra", "/newsroom", "/faq", "/news", "/news/12"]) {
    assert.equal(isPublicSeoPath(path), false, path);
  }
});

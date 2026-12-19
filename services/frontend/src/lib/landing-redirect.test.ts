import test from "node:test";
import assert from "node:assert/strict";
import { authenticatedLandingRedirect } from "./landing-redirect.ts";

test("redirects only the authenticated landing to the cabinet dashboard", () => {
  assert.equal(authenticatedLandingRedirect("/", true), "/dashboard");
  assert.equal(authenticatedLandingRedirect("/", false), null);
  assert.equal(authenticatedLandingRedirect("/pricing", true), null);
  assert.equal(authenticatedLandingRedirect("/dashboard", true), null);
});

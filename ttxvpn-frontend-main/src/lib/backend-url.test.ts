import assert from "node:assert/strict";
import test from "node:test";
import { BACKEND_API_PREFIX, buildBackendUrl } from "./api/backend-url.ts";

test("buildBackendUrl uses the unversioned /api prefix", () => {
  assert.equal(BACKEND_API_PREFIX, "/api");
  assert.equal(buildBackendUrl("http://backend:8080", "/plans"), "http://backend:8080/api/plans");
  assert.doesNotMatch(buildBackendUrl("http://backend:8080", "/me"), /\/api\/v1(?:\/|$)/);
});

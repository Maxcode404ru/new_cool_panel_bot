import assert from "node:assert/strict";
import test from "node:test";
import { isServerActionRequest } from "./server-action-request.ts";

test("detects a POST request carrying the Next Server Action marker", () => {
  const request = new Request("https://example.test/login", {
    method: "POST",
    headers: { "Next-Action": "x" },
  });

  assert.equal(isServerActionRequest(request), true);
});

test("does not classify ordinary POSTs or non-POST requests as Server Actions", () => {
  const ordinaryPost = new Request("https://example.test/api/auth/logout", { method: "POST" });
  const markedGet = new Request("https://example.test/login", {
    headers: { "Next-Action": "x" },
  });

  assert.equal(isServerActionRequest(ordinaryPost), false);
  assert.equal(isServerActionRequest(markedGet), false);
});

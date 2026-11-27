import assert from "node:assert/strict";
import test from "node:test";
import {
  parseSubscriptionAbusePage,
  parseSubscriptionAbuseStatus,
  subscriptionAbuseHref,
} from "./subscription-abuse-query.ts";

test("subscription abuse defaults to open and accepts every backend status", () => {
  assert.equal(parseSubscriptionAbuseStatus(undefined), "open");
  assert.equal(parseSubscriptionAbuseStatus(""), "all");
  assert.equal(parseSubscriptionAbuseStatus("all"), "all");
  for (const status of ["open", "blocked", "blocked_until", "reissued", "dismissed", "resolved"]) {
    assert.equal(parseSubscriptionAbuseStatus(status), status);
  }
  assert.equal(parseSubscriptionAbuseStatus("unknown"), "open");
});

test("subscription abuse page keeps a positive integer and falls back to one", () => {
  assert.equal(parseSubscriptionAbusePage(undefined), 1);
  assert.equal(parseSubscriptionAbusePage("3"), 3);
  assert.equal(parseSubscriptionAbusePage("3.9"), 3);
  assert.equal(parseSubscriptionAbusePage("0"), 1);
  assert.equal(parseSubscriptionAbusePage("-2"), 1);
  assert.equal(parseSubscriptionAbusePage("not-a-page"), 1);
});

test("subscription abuse links keep the selected filter and page", () => {
  assert.equal(
    subscriptionAbuseHref("all", 2),
    "/admin/security?status=all&page=2",
  );
  assert.equal(
    subscriptionAbuseHref("blocked_until", 1, "/admin/security", { section: "anti-sharing" }),
    "/admin/security?section=anti-sharing&status=blocked_until&page=1",
  );
  assert.equal(
    subscriptionAbuseHref("open", 0),
    "/admin/security?status=open&page=1",
  );
});

import assert from "node:assert/strict";
import test from "node:test";
import { parseSubscriptionAbuseActionBody } from "./subscription-abuse-action-input.ts";

function request(body: string): Request {
  return new Request("http://localhost/api/cabinet/admin/subscription-abuse/1/action", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
  });
}

test("malformed JSON and non-object action bodies return 400", async () => {
  for (const body of ["{", "null", "[]", '"ban"', "1", "true"]) {
    assert.deepEqual(await parseSubscriptionAbuseActionBody(request(body)), {
      ok: false,
      status: 400,
      error: "invalid_body",
    });
  }
});

test("accepts each supported action and only includes duration for a timed ban", async () => {
  for (const action of ["ban", "reissue", "dismiss"] as const) {
    assert.deepEqual(await parseSubscriptionAbuseActionBody(request(JSON.stringify({ action }))), {
      ok: true,
      body: { action },
    });
  }
  assert.deepEqual(await parseSubscriptionAbuseActionBody(request(JSON.stringify({ action: "ban_period", duration_days: 7 }))), {
    ok: true,
    body: { action: "ban_period", duration_days: 7 },
  });
});

test("rejects unsupported actions and invalid timed-ban durations", async () => {
  assert.deepEqual(await parseSubscriptionAbuseActionBody(request(JSON.stringify({ action: "unknown" }))), {
    ok: false,
    status: 422,
    error: "invalid_abuse_action",
  });
  for (const duration_days of [undefined, 0, 3651, 1.5, "7"]) {
    assert.deepEqual(
      await parseSubscriptionAbuseActionBody(request(JSON.stringify({ action: "ban_period", duration_days }))),
      { ok: false, status: 422, error: "invalid_ban_duration" },
    );
  }
  assert.deepEqual(await parseSubscriptionAbuseActionBody(request(JSON.stringify({ action: "ban", duration_days: 7 }))), {
    ok: false,
    status: 422,
    error: "invalid_body",
  });
});

import assert from "node:assert/strict";
import test from "node:test";
import { currentPlanLabel, giftHoldStatus, subscriptionFreeze, trafficResetAt } from "./subscription-display.ts";
import { formatDate } from "./format.ts";

test("current plan label prefers the localized backend label over the stored plan key", () => {
  assert.equal(currentPlanLabel({ current_plan_name: "STANDARD", current_plan_display_name: "PLUS" }), "PLUS");
  assert.equal(currentPlanLabel({ current_plan_name: "STANDARD", current_plan_display_name: "PLUS EN" }), "PLUS EN");
});

test("current plan label falls back to the plan key for older backends and unresolved plans", () => {
  assert.equal(currentPlanLabel({ current_plan_name: "STANDARD" }), "STANDARD");
  assert.equal(currentPlanLabel({ current_plan_name: "STANDARD", current_plan_display_name: null }), "STANDARD");
  assert.equal(currentPlanLabel({ current_plan_name: "STANDARD", current_plan_display_name: "  " }), "STANDARD");
  assert.equal(currentPlanLabel({ current_plan_name: null, current_plan_display_name: null }), null);
  assert.equal(currentPlanLabel(null), null);
});

test("frozen subscription keeps the remaining term rounded up to whole days", () => {
  assert.deepEqual(
    subscriptionFreeze({ subscription_frozen_at: "2026-10-28T12:00:00+00:00", subscription_frozen_seconds: 86_400 * 12 + 1 }),
    { frozenAt: "2026-10-28T12:00:00+00:00", remainingDays: 13 },
  );
  assert.equal(subscriptionFreeze({ subscription_frozen_at: "2026-10-28T12:00:00Z", subscription_frozen_seconds: 86_400 })?.remainingDays, 1);
  assert.equal(subscriptionFreeze({ subscription_frozen_at: "2026-10-28T12:00:00Z", subscription_frozen_seconds: 59 })?.remainingDays, 1);
});

test("frozen subscription without a usable remaining term shows zero days", () => {
  for (const seconds of [null, undefined, 0, -10, Number.NaN]) {
    assert.equal(subscriptionFreeze({ subscription_frozen_at: "2026-10-28T12:00:00Z", subscription_frozen_seconds: seconds })?.remainingDays, 0);
  }
});

test("traffic reset date is returned only for a known mode and a valid timestamp", () => {
  const at = "2027-01-31T00:00:00+00:00";
  assert.equal(trafficResetAt({ traffic_reset_mode: "global_monthly", traffic_reset_at: at }), at);
  assert.equal(trafficResetAt({ traffic_reset_mode: "billing_cycle_monthly", traffic_reset_at: at }), at);
  assert.equal(trafficResetAt({ traffic_reset_mode: null, traffic_reset_at: at }), null);
  assert.equal(trafficResetAt({ traffic_reset_mode: "unknown", traffic_reset_at: at }), null);
  assert.equal(trafficResetAt({ traffic_reset_mode: "global_monthly", traffic_reset_at: null }), null);
  assert.equal(trafficResetAt({ traffic_reset_mode: "global_monthly", traffic_reset_at: "not-a-date" }), null);
  assert.equal(trafficResetAt(null), null);
});

test("a clamped end-of-month reset date is rendered without changing the backend date", () => {
  const at = trafficResetAt({
    traffic_reset_mode: "billing_cycle_monthly",
    traffic_reset_at: "2027-02-28T00:00:00+00:00",
  });
  assert.equal(at, "2027-02-28T00:00:00+00:00");
  assert.equal(formatDate(at!, "ru"), "28.02.2027");
  assert.equal(formatDate(at!, "en"), "02/28/2027");
});

test("missing or invalid freeze timestamp means the subscription is not frozen", () => {
  assert.equal(subscriptionFreeze({}), null);
  assert.equal(subscriptionFreeze({ subscription_frozen_at: null, subscription_frozen_seconds: 86_400 }), null);
  assert.equal(subscriptionFreeze({ subscription_frozen_at: "", subscription_frozen_seconds: 86_400 }), null);
  assert.equal(subscriptionFreeze({ subscription_frozen_at: "not-a-date", subscription_frozen_seconds: 86_400 }), null);
  assert.equal(subscriptionFreeze(null), null);
});

test("gift hold status exposes only the two known states and falls back on older backends", () => {
  assert.equal(giftHoldStatus({ gift_hold_status: "personal_period" }), "personal_period");
  assert.equal(giftHoldStatus({ gift_hold_status: "gift_paused" }), "gift_paused");
  for (const value of [null, undefined, "", "held", "PERSONAL_PERIOD", 1]) {
    assert.equal(giftHoldStatus({ gift_hold_status: value as string | null }), null);
  }
  assert.equal(giftHoldStatus({}), null);
  assert.equal(giftHoldStatus(null), null);
});

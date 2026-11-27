import assert from "node:assert/strict";
import test from "node:test";
import { carriedAddonQuantityForPlan, resolveRenewalSelection } from "./subscription-renewal.ts";

const plans = [
  {
    id: 10,
    name: "STANDARD",
    short_name: "STD",
    description: null,
    price: "100.00",
    duration_days: 30,
    traffic_limit_bytes: null,
    device_limit: 3,
    device_limit_max: 5,
    plan_type: "periodic" as const,
    periods: [
      { id: 101, duration_days: 30, price: "100.00" },
      { id: 102, duration_days: 90, price: "250.00" },
    ],
  },
  {
    id: 20,
    name: "PREMIUM",
    short_name: "PRO",
    description: null,
    price: "200.00",
    duration_days: 30,
    traffic_limit_bytes: null,
    device_limit: 5,
    device_limit_max: 8,
    plan_type: "periodic" as const,
    periods: [{ id: 201, duration_days: 30, price: "200.00" }],
  },
];

function subscription(overrides: Record<string, unknown> = {}) {
  return {
    subscription_status: "active" as const,
    current_plan_name: "STANDARD",
    subscription_expires_at: null,
    traffic_limit_bytes: null,
    traffic_used_bytes: 0,
    device_limit: 4,
    device_limit_max: 5,
    device_addon_count: 1,
    device_addon_pending_count: null,
    devices_connected: 0,
    subscription_url: null,
    squads: [],
    renewal_price: "100.00",
    renewal_duration_days: 90,
    renewal_plan_price: "100.00",
    renewal_device_addon_price: "0.00",
    ...overrides,
  };
}

test("resolveRenewalSelection prefers exact backend plan and period IDs", () => {
  assert.deepEqual(resolveRenewalSelection(subscription({ current_plan_id: 10, current_plan_period_id: 102 }), plans), {
    plan: plans[0],
    periodId: 102,
    carriedAddonQuantity: 1,
  });
});

test("resolveRenewalSelection falls back to plan name and duration", () => {
  assert.deepEqual(resolveRenewalSelection(subscription(), plans), {
    plan: plans[0],
    periodId: 102,
    carriedAddonQuantity: 1,
  });
});

test("renamed display labels preserve renewal selection and carried device slots", () => {
  const renamedPlans = plans.map((plan) => ({ ...plan, display_name: plan.id === 10 ? "PLUS" : "PRO" }));
  const renewal = resolveRenewalSelection(subscription(), renamedPlans);
  assert.equal(renewal.plan?.id, 10);
  assert.equal(renewal.periodId, 102);
  assert.equal(carriedAddonQuantityForPlan(subscription({ device_addon_pending_count: 2 }), renamedPlans[0]), 2);
});

test("resolveRenewalSelection returns no selection for an unavailable plan", () => {
  const selection = resolveRenewalSelection(subscription({ current_plan_name: "ARCHIVED" }), plans);
  assert.equal(selection.plan, null);
  assert.equal(selection.periodId, null);
});

test("carried renewal slots use the pending target and stay inside the same-plan cap", () => {
  assert.equal(carriedAddonQuantityForPlan(subscription({ device_addon_pending_count: 2 }), plans[0]), 2);
  assert.equal(carriedAddonQuantityForPlan(subscription({ device_addon_count: 8 }), plans[0]), 2);
  assert.equal(carriedAddonQuantityForPlan(subscription({ subscription_status: "expired" }), plans[0]), 0);
});

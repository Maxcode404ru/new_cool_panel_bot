import assert from "node:assert/strict";
import test from "node:test";
import type { CabinetPlan } from "./api/plans.ts";
import { sanitizeNextPath } from "./navigation.ts";
import {
  landingPlanLoginHref,
  resolveSubscriptionPreselection,
  subscriptionManageSelectionPath,
} from "./subscription-selection.ts";

function plan(overrides: Partial<CabinetPlan> = {}): CabinetPlan {
  return {
    id: 10,
    name: "STANDARD",
    short_name: "std",
    price: "100.00",
    duration_days: 30,
    traffic_limit_bytes: null,
    device_limit: 3,
    device_limit_max: 5,
    plan_type: "periodic",
    periods: [
      { id: 101, duration_days: 30, price: "100.00" },
      { id: 102, duration_days: 90, price: "250.00" },
    ],
    ...overrides,
  };
}

test("landing selection carries only plan and period identifiers through safe next", () => {
  const managePath = subscriptionManageSelectionPath(10, 102);
  assert.equal(managePath, "/subscription/manage?plan_id=10&period_id=102");

  const href = landingPlanLoginHref(plan(), 102);
  assert.ok(href);
  const loginUrl = new URL(href, "https://frontend.invalid");
  assert.equal(loginUrl.pathname, "/login");
  const next = loginUrl.searchParams.get("next");
  assert.equal(next, managePath);
  assert.equal(sanitizeNextPath(next), managePath);
  assert.equal(href.includes("price"), false);
  assert.equal(href.includes("100"), false);
  assert.equal(href.includes("250"), false);
});

test("landing offers no selection for trial, daily or missing and invalid periods", () => {
  for (const plan_type of ["trial", "daily"] as const) {
    assert.equal(landingPlanLoginHref(plan({ plan_type, periods: [] }), null), null);
    assert.equal(landingPlanLoginHref(plan({ plan_type }), 102), null);
  }
  assert.equal(landingPlanLoginHref(plan({ periods: [] }), null), null);
  assert.equal(landingPlanLoginHref(plan(), 999), null);
  for (const id of [0, -1, 1.5, 2147483648]) {
    assert.equal(landingPlanLoginHref(plan({ periods: [{ id, duration_days: 30, price: "100" }] }), id), null);
  }
});

test("a period removed after login does not select the remaining period", () => {
  const advertised = plan();
  const href = landingPlanLoginHref(advertised, 102);
  assert.ok(href);
  const next = new URL(href, "https://frontend.invalid").searchParams.get("next");
  assert.ok(next);
  const params = new URL(next, "https://frontend.invalid").searchParams;
  const personal = plan({ periods: advertised.periods.filter(({ id }) => id !== 102) });
  assert.equal(resolveSubscriptionPreselection(Object.fromEntries(params), [personal]), null);
});

test("preselection matches the current personal catalog and keeps the non-shortest period", () => {
  assert.deepEqual(
    resolveSubscriptionPreselection({ plan_id: "10", period_id: "102" }, [plan()]),
    { planId: 10, periodId: 102 },
  );
});

test("unavailable or malformed preselection never substitutes another plan or period", () => {
  const plans = [
    plan(),
    plan({ id: 20, name: "OTHER", periods: [{ id: 201, duration_days: 30, price: "200.00" }] }),
  ];
  for (const params of [
    { plan_id: "999", period_id: "102" },
    { plan_id: "10", period_id: "999" },
    { plan_id: "10", period_id: "201" },
    { plan_id: "10" },
    { plan_id: "10", period_id: "" },
    { plan_id: "10", period_id: "0102" },
    { plan_id: "10.0", period_id: "102" },
    { plan_id: "0", period_id: "102" },
    { plan_id: "10", period_id: "not-an-id" },
    { plan_id: ["10", "20"], period_id: "102" },
    { plan_id: "10", period_id: ["102", "201"] },
    {},
  ]) {
    assert.equal(resolveSubscriptionPreselection(params, plans), null, JSON.stringify(params));
  }
});

test("non-purchasable or absent plans are rejected even with matching period ids", () => {
  const archivedWithoutPeriods = plan({ id: 30, periods: [], plan_type: "periodic" });
  const dailyWithPeriods = plan({ id: 40, plan_type: "daily" });
  const plans = [archivedWithoutPeriods, dailyWithPeriods];
  assert.equal(resolveSubscriptionPreselection({ plan_id: "30", period_id: "101" }, plans), null);
  assert.equal(resolveSubscriptionPreselection({ plan_id: "40", period_id: "101" }, plans), null);
  assert.equal(resolveSubscriptionPreselection({ plan_id: "40", period_id: "101" }, []), null);
});

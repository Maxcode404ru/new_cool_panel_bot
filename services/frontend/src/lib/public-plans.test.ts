import assert from "node:assert/strict";
import test from "node:test";
import {
  aggregatePlanLocationEntries,
  aggregatePlanLocations,
  catalogPeriodDurations,
  formatPublicPrice,
  planLocationCount,
  planMinimumPrice,
  planPriceForDuration,
  planPriceOptions,
} from "./public-plans.ts";
import type { CabinetPlan } from "./api/plans.ts";

function plan(overrides: Partial<CabinetPlan>): CabinetPlan {
  return {
    id: 1,
    name: "Standard",
    short_name: "std",
    price: "300.00",
    duration_days: 30,
    traffic_limit_bytes: null,
    device_limit: 3,
    device_limit_max: 5,
    plan_type: "periodic",
    periods: [
      { id: 1, duration_days: 30, price: "300.00" },
      { id: 2, duration_days: 90, price: "750.00" },
    ],
    ...overrides,
  };
}

test("planMinimumPrice uses the cheapest selectable period", () => {
  assert.equal(planMinimumPrice(plan({})), 300);
  assert.equal(planMinimumPrice(plan({ periods: [], price: "199.00" })), 199);
  assert.equal(planMinimumPrice(plan({ periods: [], price: "bad" })), 0);
});

test("plan locations are unique and keep plan names", () => {
  const catalog = [
    plan({
      name: "Standard",
      location_categories: [{ name: "Europe", locations: [{ id: 1, name: "Germany", icon_revision: null }, { id: 2, name: "France", icon_revision: null }] }],
    }),
    plan({
      id: 2,
      name: "Pro",
      display_name: "Pro",
      location_categories: [{ name: "Europe", locations: [{ id: 1, name: "Germany", icon_revision: null }] }],
    }),
  ];
  assert.equal(planLocationCount(catalog[0]), 2);
  assert.deepEqual(aggregatePlanLocations(catalog), [
    { name: "France", planNames: ["Standard"] },
    { name: "Germany", planNames: ["Pro", "Standard"] },
  ]);
});

test("canonical squad locations take precedence over deprecated categories, including empty arrays", () => {
  const old = [{ name: "Old", locations: [{ id: 2, name: "Old", icon_revision: null }] }];
  const location = { id: 1, name: "New", country_code: "us", flag_url: "/api/flags/us.svg", flag_emoji: "🇺🇸" };
  assert.equal(planLocationCount(plan({ locations: [location], location_categories: old })), 1);
  assert.deepEqual(aggregatePlanLocations([plan({ locations: [location], location_categories: old })]), [{ name: "New", planNames: ["Standard"] }]);
  assert.equal(planLocationCount(plan({ locations: [], location_categories: old })), 0);
});

test("grouped locations override flat and legacy values, including empty groups", () => {
  const location = { id: 1, name: "Finland", country_code: "fi", flag_url: "/api/flags/fi.svg", flag_emoji: "🇫🇮" };
  const item = plan({ locations: [], location_groups: [{ squad_id: "fast", name: "FAST", locations: [location] }, { squad_id: "empty", name: "EMPTY", locations: [] }] });
  assert.equal(planLocationCount(item), 1);
  assert.deepEqual(aggregatePlanLocations([item]), [{ name: "Finland", planNames: ["Standard"] }]);
  assert.deepEqual(aggregatePlanLocationEntries([item]), [{ name: "Finland", countryCode: "fi" }]);
  assert.equal(planLocationCount(plan({ locations: [location], location_groups: [] })), 0);
});

test("plan period options come from backend periods or fall back to the base price", () => {
  const withPeriods = plan({
    periods: [
      { id: 2, duration_days: 90, price: "750.00", discount_percent: 10 },
      { id: 1, duration_days: 30, price: "300.00" },
    ],
  });
  assert.deepEqual(planPriceOptions(withPeriods), [
    { periodId: 1, durationDays: 30, price: 300, discountPercent: null },
    { periodId: 2, durationDays: 90, price: 750, discountPercent: 10 },
  ]);
  assert.deepEqual(planPriceForDuration(withPeriods, 90), { periodId: 2, durationDays: 90, price: 750, discountPercent: 10 });
  assert.equal(planPriceForDuration(withPeriods, 360), null);

  const baseOnly = plan({ periods: [], duration_days: 1, price: "49.00", discount_percent: null });
  assert.deepEqual(planPriceOptions(baseOnly), [{ periodId: null, durationDays: 1, price: 49, discountPercent: null }]);
  assert.deepEqual(catalogPeriodDurations([withPeriods, baseOnly]), [1, 30, 90]);
});

test("public price formatting keeps whole rubles readable in both locales", () => {
  assert.equal(formatPublicPrice("149.00", "ru"), "149 ₽");
  assert.equal(formatPublicPrice(1290.5, "en"), "1,290.5 ₽");
  assert.equal(formatPublicPrice("bad", "ru"), "0 ₽");
});

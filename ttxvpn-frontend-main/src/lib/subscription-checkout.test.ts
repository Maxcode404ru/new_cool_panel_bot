import assert from "node:assert/strict";
import test from "node:test";
import type { CabinetPlan } from "./api/plans.ts";
import { checkoutDiscount, clampAddonQuantity, maxAddonQuantity, periodSavings, quoteCheckoutDiscount } from "./subscription-checkout.ts";

function plan(deviceLimit: number, deviceLimitMax: number | null): CabinetPlan {
  return { device_limit: deviceLimit, device_limit_max: deviceLimitMax, periods: [] } as unknown as CabinetPlan;
}

function period(id: number, durationDays: number, price: string) {
  return { id, duration_days: durationDays, price } as CabinetPlan["periods"][number];
}

test("maxAddonQuantity uses the plan cap and falls back for uncapped plans", () => {
  assert.equal(maxAddonQuantity(plan(3, 10)), 7);
  assert.equal(maxAddonQuantity(plan(3, 10), 2), 5);
  assert.equal(maxAddonQuantity(plan(5, 10), 4), 1);
  assert.equal(maxAddonQuantity(plan(5, 10), 8), 0);
  assert.equal(maxAddonQuantity(plan(3, 10), Number.NaN), 7);
  assert.equal(maxAddonQuantity(plan(3, 3)), 0);
  assert.equal(maxAddonQuantity(plan(5, 2)), 0);
  assert.equal(maxAddonQuantity(plan(3, null)), 20);
  assert.equal(maxAddonQuantity(plan(3, null), 8), 20);
});

test("clampAddonQuantity keeps the quantity inside the allowed range", () => {
  assert.equal(clampAddonQuantity(plan(3, 10), 4), 4);
  assert.equal(clampAddonQuantity(plan(3, 10), 99), 7);
  assert.equal(clampAddonQuantity(plan(5, 10), 99, 4), 1);
  assert.equal(clampAddonQuantity(plan(3, 10), -1), 0);
  assert.equal(clampAddonQuantity(plan(3, 10), 2.7), 2);
  assert.equal(clampAddonQuantity(plan(3, 10), undefined), 0);
  assert.equal(clampAddonQuantity(plan(3, 10), Number.NaN), 0);
});

test("checkoutDiscount displays the exact difference between catalog and quoted plan prices", () => {
  assert.deepEqual(checkoutDiscount("1000.00", "900.00", 10), { amount: 100, percent: 10 });
  assert.deepEqual(checkoutDiscount("250.50", "243.00", 3), { amount: 7.5, percent: 3 });
});

test("checkoutDiscount hides absent, unchanged, malformed, or invalid discount data", () => {
  assert.equal(checkoutDiscount(undefined, "900.00", 10), null);
  assert.equal(checkoutDiscount("1000.00", "1000.00", null), null);
  assert.equal(checkoutDiscount("1000.00", "1000.00", 10), null);
  assert.equal(checkoutDiscount("1000.00", "1100.00", 10), null);
  assert.equal(checkoutDiscount("not-a-price", "900.00", 10), null);
  assert.equal(checkoutDiscount("1000.00", "900.00", 0), null);
});

test("quoteCheckoutDiscount uses the backend amount without recalculating it from catalog prices", () => {
  assert.deepEqual(
    quoteCheckoutDiscount({ plan_price: "987.66", discount_amount: "12.34", discount_percent: 25 }, undefined, 1),
    { amount: 12.34, percent: 25 },
  );
});

test("quoteCheckoutDiscount hides no-discount and incomplete or invalid quote data", () => {
  assert.equal(
    quoteCheckoutDiscount({ plan_price: "900.00", discount_amount: "0.00", discount_percent: null }, "1000.00", 10),
    null,
  );
  assert.equal(
    quoteCheckoutDiscount({ plan_price: "900.00", discount_percent: 10 }, "1000.00", 10),
    null,
  );
  assert.equal(
    quoteCheckoutDiscount({ plan_price: "900.00", discount_amount: "10.00" }, "1000.00", 10),
    null,
  );
  assert.equal(
    quoteCheckoutDiscount({ plan_price: "900.00", discount_amount: "not-a-price", discount_percent: 10 }, "1000.00", 10),
    null,
  );
  assert.equal(
    quoteCheckoutDiscount({ plan_price: "900.00", discount_amount: "-1.00", discount_percent: 10 }, "1000.00", 10),
    null,
  );
  assert.equal(
    quoteCheckoutDiscount({ plan_price: "900.00", discount_amount: "10.00", discount_percent: 0 }, "1000.00", 10),
    null,
  );
});

test("quoteCheckoutDiscount retains catalog calculation when the backend omits the new fields", () => {
  assert.deepEqual(
    quoteCheckoutDiscount({ plan_price: "900.00" }, "1000.00", 10),
    { amount: 100, percent: 10 },
  );
});

test("periodSavings compares the per-day price against the shortest period", () => {
  const base = period(1, 30, "300.00");

  assert.equal(periodSavings(base, base), null);
  assert.equal(periodSavings(period(2, 90, "900.00"), base), null);

  const saving = periodSavings(period(2, 90, "810.00"), base);
  assert.ok(saving);
  assert.equal(Math.round(saving.amount), 90);
  assert.equal(saving.percent, 10);
});

test("periodSavings ignores missing or malformed period data", () => {
  const base = period(1, 30, "300.00");

  assert.equal(periodSavings(period(2, 90, "810.00"), null), null);
  assert.equal(periodSavings(period(2, 0, "100.00"), base), null);
  assert.equal(periodSavings(period(2, 90, "not-a-price"), base), null);
  assert.equal(periodSavings(period(2, 90, "-10.00"), base), null);
  assert.equal(periodSavings(period(2, 90, "899.999"), base), null);
});

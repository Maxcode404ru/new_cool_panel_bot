import assert from "node:assert/strict";
import test from "node:test";
import { effectivePlanDiscountPercent } from "./plan-discount.ts";

const communityOffer = { enabled: true, is_member: true, discount_percent: 3, plan_ids: [1], benefits: { discount_enabled: true } };

test("shows the backend effective discount instead of the community percent", () => {
  const plan = { id: 1, discount_percent: 30, periods: [{ id: 10, discount_percent: 30 }, { id: 11, discount_percent: 30 }] };

  assert.equal(effectivePlanDiscountPercent(plan, null, communityOffer, 123), 30);
  assert.equal(effectivePlanDiscountPercent(plan, 11, communityOffer, 123), 30);
});

test("never sums discounts from different sources", () => {
  const plan = { id: 1, discount_percent: 10, periods: [{ id: 10, discount_percent: 10 }] };

  assert.equal(effectivePlanDiscountPercent(plan, null, communityOffer, 123), 10);
  assert.equal(effectivePlanDiscountPercent(plan, 10, communityOffer, 123), 10);
});

test("uses the selected period discount and the highest period discount for the card", () => {
  const plan = { id: 1, discount_percent: 5, periods: [{ id: 10, discount_percent: 5 }, { id: 11, discount_percent: 20 }] };

  assert.equal(effectivePlanDiscountPercent(plan, 10, null, null), 5);
  assert.equal(effectivePlanDiscountPercent(plan, 11, null, null), 20);
  assert.equal(effectivePlanDiscountPercent(plan, null, null, null), 20);
});

test("hides the badge when the backend reports no discount", () => {
  const plan = { id: 1, discount_percent: null, periods: [{ id: 10, discount_percent: null }] };

  assert.equal(effectivePlanDiscountPercent(plan, null, communityOffer, 123), null);
  assert.equal(effectivePlanDiscountPercent(plan, 10, communityOffer, 123), null);
});

test("falls back to the plan discount for periods or plans without the period field", () => {
  assert.equal(effectivePlanDiscountPercent({ id: 1, discount_percent: 15, periods: [{ id: 10 }] }, 10, null, null), 15);
  assert.equal(effectivePlanDiscountPercent({ id: 1, discount_percent: 15, periods: [] }, null, null, null), 15);
});

test("ignores invalid backend percents", () => {
  for (const value of [0, -5, 101, 12.5]) {
    const plan = { id: 1, discount_percent: value, periods: [{ id: 10, discount_percent: value }] };
    assert.equal(effectivePlanDiscountPercent(plan, null, communityOffer, 123), null);
  }
});

test("keeps the community badge with an older backend without discount fields", () => {
  const plan = { id: 1, periods: [{ id: 10 }] };

  assert.equal(effectivePlanDiscountPercent(plan, null, communityOffer, 123), 3);
  assert.equal(effectivePlanDiscountPercent(plan, 10, communityOffer, null), null);
  assert.equal(effectivePlanDiscountPercent({ id: 2, periods: [] }, null, communityOffer, 123), null);
});

import assert from "node:assert/strict";
import test from "node:test";
import { execFileSync } from "node:child_process";
import { communityDiscountPercentForPlan, communityFreePlanNotice } from "./promo-offer.ts";

const freePlan = { plan_id: 3, duration_days: 7 };

test("shows the free plan offer until membership is confirmed", () => {
  assert.deepEqual(
    communityFreePlanNotice({ enabled: true, benefits: { free_subscription: freePlan }, free_subscription_claim_status: null }, 123),
    { state: "offer", days: 7 },
  );
});

test("uses the backend claim status for a confirmed member", () => {
  for (const status of ["available", "claimed", "not_eligible"] as const) {
    assert.deepEqual(
      communityFreePlanNotice({ enabled: true, benefits: { free_subscription: freePlan }, free_subscription_claim_status: status }, 123),
      { state: status, days: 7 },
    );
  }
});

test("hides the free plan notice when the offer or the benefit is off", () => {
  assert.equal(communityFreePlanNotice(null, 123), null);
  assert.equal(communityFreePlanNotice({ enabled: false, benefits: { free_subscription: freePlan } }, 123), null);
  assert.equal(communityFreePlanNotice({ enabled: true, benefits: { free_subscription: null } }, 123), null);
  assert.equal(communityFreePlanNotice({ enabled: true }, 123), null);
});

test("keeps the configured community discount percent unchanged", () => {
  const offer = { enabled: true, is_member: true, discount_percent: 3, plan_ids: [1], benefits: { discount_enabled: true } };
  assert.equal(communityDiscountPercentForPlan(offer, 1, 123), 3);
  assert.equal(communityDiscountPercentForPlan({ ...offer, benefits: { discount_enabled: false } }, 1, 123), null);
});

test("hides cached community benefits for users without a linked Telegram ID", () => {
  const offer = {
    enabled: true,
    is_member: true,
    discount_percent: 15,
    plan_ids: [1],
    benefits: { discount_enabled: true, free_subscription: freePlan },
  };

  assert.equal(communityDiscountPercentForPlan(offer, 1, null), null);
  assert.equal(communityDiscountPercentForPlan({ ...offer, is_member: null }, 1, null), null);
  for (const claim of [null, "available", "claimed", "not_eligible"] as const) {
    assert.equal(
      communityFreePlanNotice({ ...offer, free_subscription_claim_status: claim }, null),
      null,
    );
  }
  assert.equal(
    communityFreePlanNotice({
      enabled: true,
      benefits: { free_subscription: freePlan },
      free_subscription_claim_status: null,
    }, null),
    null,
  );
});

test("server-rendered personal community benefits respect Telegram linkage", () => {
  const renderScript = `
    import { createElement } from "react";
    import ReactDOMServer from "react-dom/server";
    import { CommunityOfferNotice } from "./src/components/cabinet/balance/community-offer-notice.ts";
    import { PlanDiscountBadge } from "./src/components/cabinet/subscription/plan-discount-badge.ts";
    import { effectivePlanDiscountPercent } from "./src/lib/plan-discount.ts";
    const plan = { id: 1, periods: [{ id: 10 }] };
    const offer = {
      enabled: true,
      community_name: "TWENTUR community",
      join_url: "https://t.me/twentur",
      discount_percent: 15,
      plan_ids: [1],
      benefits: { discount_enabled: true, free_subscription: { plan_id: 3, duration_days: 7 } },
      free_subscription_claim_status: "available",
      is_member: true,
      verified_at: "2026-10-15T09:00:00Z",
    };
    const translations = {
      telegram_hint_prefix: "New promo codes are posted in Telegram:",
      community_free_plan_offer: "Members can get a free plan for {days} days.",
      community_free_plan_available: "A free plan for {days} days will be granted at the next membership check.",
      community_free_plan_claimed: "The community free plan has already been claimed.",
      community_free_plan_not_eligible: "The community free plan is granted only without an active plan.",
    };
    const render = (node) => ReactDOMServer.renderToStaticMarkup(node);
    console.log(JSON.stringify([
      render(createElement(CommunityOfferNotice, { t: translations, communityOffer: offer, telegramId: null })),
      render(createElement(CommunityOfferNotice, { t: translations, communityOffer: offer, telegramId: 123 })),
      render(createElement(PlanDiscountBadge, { percent: effectivePlanDiscountPercent(plan, null, offer, null), label: "Discount: {percent}%" })),
      render(createElement(PlanDiscountBadge, { percent: effectivePlanDiscountPercent(plan, null, offer, 123), label: "Discount: {percent}%" })),
    ]));
  `;
  const [unlinkedNotice, linkedNotice, unlinkedBadge, linkedBadge] = JSON.parse(execFileSync(process.execPath, [
    "--experimental-strip-types",
    "--input-type=module",
    "-e",
    renderScript,
  ], { encoding: "utf8" })) as [string, string, string, string];

  assert.match(unlinkedNotice, /href="https:\/\/t\.me\/twentur"/);
  assert.match(unlinkedNotice, /New promo codes are posted in Telegram:/);
  assert.doesNotMatch(unlinkedNotice, /free plan|membership check/i);
  assert.match(linkedNotice, /will be granted at the next membership check/);
  assert.equal(unlinkedBadge, "");
  assert.match(linkedBadge, /Discount: 15%/);
});

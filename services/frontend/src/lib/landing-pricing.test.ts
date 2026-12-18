import assert from "node:assert/strict";
import test from "node:test";
import {
  landingArrowState,
  landingCarouselEnabled,
  landingClickSuppressedAfterDrag,
  landingDragMoved,
  landingDragScrollLeft,
  landingDragUpdate,
  landingHighlightedIndex,
  landingPlanKind,
  resolveLandingDuration,
  resolveLandingPlanDescription,
  selectLandingPlans,
} from "./landing-pricing.ts";
import type { CabinetPlan } from "./api/plans.ts";

function plan(overrides: Partial<CabinetPlan>): CabinetPlan {
  return {
    id: 1,
    name: "GO",
    short_name: "go",
    price: "149.00",
    duration_days: 30,
    traffic_limit_bytes: null,
    device_limit: 5,
    device_limit_max: 10,
    plan_type: "periodic",
    periods: [
      { id: 1, duration_days: 30, price: "149.00" },
      { id: 2, duration_days: 180, price: "745.00" },
    ],
    ...overrides,
  };
}

test("carousel ignores 1-3 plans and enables for more than 3", () => {
  assert.equal(landingCarouselEnabled(0), false);
  assert.equal(landingCarouselEnabled(1), false);
  assert.equal(landingCarouselEnabled(3), false);
  assert.equal(landingCarouselEnabled(4), true);
  assert.equal(landingCarouselEnabled(6), true);
});

test("duration resolution falls back to the shortest available period", () => {
  const plans = [plan({ periods: [{ id: 1, duration_days: 180, price: "700" }, { id: 2, duration_days: 30, price: "149" }] })];
  assert.equal(resolveLandingDuration(plans, 180), 180);
  assert.equal(resolveLandingDuration(plans, 360), 30);
  assert.equal(resolveLandingDuration(plans, null), 30);
  assert.equal(resolveLandingDuration([], null), null);
});

test("selecting plans filters unsupported periods and falls back to base price", () => {
  const plans = [
    plan({ id: 1, periods: [{ id: 1, duration_days: 30, price: "149" }, { id: 2, duration_days: 90, price: "399" }] }),
    plan({ id: 2, name: "DAILY", plan_type: "daily", periods: [], duration_days: 1, price: "49" }),
    plan({ id: 3, name: "LONG", periods: [{ id: 3, duration_days: 180, price: "900" }] }),
  ];
  assert.deepEqual(
    selectLandingPlans(plans, 30).map(({ plan: item, option }) => [item.name, option.price]),
    [["GO", 149]],
  );
  assert.deepEqual(
    selectLandingPlans(plans, 1).map(({ plan: item, option }) => [item.name, option.durationDays, option.price]),
    [["DAILY", 1, 49]],
  );
  assert.deepEqual(
    selectLandingPlans(plans, null).map(({ plan: item }) => item.name),
    ["GO", "DAILY", "LONG"],
  );
});

test("plan kind, highlight index and backend description selection", () => {
  assert.equal(landingPlanKind("periodic"), "periodic");
  assert.equal(landingPlanKind("trial"), "trial");
  assert.equal(landingPlanKind("daily"), "daily");
  assert.equal(landingPlanKind("unknown"), "periodic");

  assert.equal(landingHighlightedIndex(1), -1);
  assert.equal(landingHighlightedIndex(3), 1);
  assert.equal(landingHighlightedIndex(4), 2);

  const fallback = { periodic: "Fallback periodic", daily: "Fallback daily", trial: "Fallback trial" };
  assert.equal(resolveLandingPlanDescription(plan({ description: "  Backend text  " }), "periodic", fallback), "Backend text");
  assert.equal(resolveLandingPlanDescription(plan({ description: "   " }), "periodic", fallback), "Fallback periodic");
  assert.equal(resolveLandingPlanDescription(plan({ description: null }), "daily", fallback), "Fallback daily");
});

test("arrow states and drag helpers cover boundaries", () => {
  assert.deepEqual(landingArrowState(0, 300, 1000), { prev: false, next: true });
  assert.deepEqual(landingArrowState(1, 300, 1000), { prev: false, next: true });
  assert.deepEqual(landingArrowState(350, 300, 650), { prev: true, next: false });
  assert.deepEqual(landingArrowState(650, 300, 650), { prev: true, next: false });

  assert.equal(landingDragMoved(100, 104), false);
  assert.equal(landingDragMoved(100, 105), true);
  assert.equal(landingDragMoved(100, 50), true);
  assert.equal(landingDragScrollLeft(200, 300, 250), 250);
  assert.equal(landingDragScrollLeft(100, 300, 350), 50);
  assert.equal(landingDragScrollLeft(10, 300, 100), 210);
  assert.equal(landingDragScrollLeft(10, 100, 300), 0);

  assert.deepEqual(
    landingDragUpdate({ startLeft: 100, startX: 300, clientX: 303, alreadyMoved: false }),
    { moved: false, scrollLeft: 100 },
  );
  assert.deepEqual(
    landingDragUpdate({ startLeft: 100, startX: 300, clientX: 250, alreadyMoved: false }),
    { moved: true, scrollLeft: 150 },
  );
  assert.deepEqual(
    landingDragUpdate({ startLeft: 100, startX: 300, clientX: 300, alreadyMoved: true }),
    { moved: true, scrollLeft: 100 },
  );
  assert.equal(landingClickSuppressedAfterDrag(false), false);
  assert.equal(landingClickSuppressedAfterDrag(true), true);
});

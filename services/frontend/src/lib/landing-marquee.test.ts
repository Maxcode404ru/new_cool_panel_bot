import assert from "node:assert/strict";
import test from "node:test";
import { marqueeNeedsScroll } from "./landing-marquee.ts";

test("keeps the complete location list static when it fits the container", () => {
  assert.equal(marqueeNeedsScroll(320, 320), false);
  assert.equal(marqueeNeedsScroll(319.7, 320), false);
  assert.equal(marqueeNeedsScroll(0, 320), false);
});

test("runs the marquee only when one full list is wider than the container", () => {
  assert.equal(marqueeNeedsScroll(321, 320), true);
  assert.equal(marqueeNeedsScroll(1200, 320), true);
});

test("ignores unmeasured or hidden containers", () => {
  assert.equal(marqueeNeedsScroll(500, 0), false);
  assert.equal(marqueeNeedsScroll(500, -1), false);
  assert.equal(marqueeNeedsScroll(Number.NaN, 320), false);
  assert.equal(marqueeNeedsScroll(500, Number.POSITIVE_INFINITY), false);
});

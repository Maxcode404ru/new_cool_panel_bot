import assert from "node:assert/strict";
import test from "node:test";
import {
  CONSTELLATION_GROUP_LINK_DISTANCE,
  CONSTELLATION_MAX_LINK_DISTANCE,
  constellationGroupCount,
  constellationLinkOpacity,
  constellationNodeCount,
} from "./constellation.ts";

test("constellation keeps the reference desktop count", () => {
  assert.equal(constellationNodeCount(1440, 900), 56);
});

test("constellation count is sparse and bounded", () => {
  const desktop = constellationNodeCount(1440, 900);
  const miniApp = constellationNodeCount(390, 844);

  assert.ok(miniApp < desktop);
  assert.equal(constellationNodeCount(1, 1), 18);
  assert.equal(constellationNodeCount(10000, 10000), 96);
});

test("constellation clusters stay within a small group range", () => {
  assert.equal(constellationGroupCount(18), 3);
  assert.equal(constellationGroupCount(56), 9);
  assert.equal(constellationGroupCount(96), 12);
});

test("constellation links are faint and fall off with distance", () => {
  assert.equal(constellationLinkOpacity(0, true), 0.19);
  assert.equal(constellationLinkOpacity(0, false), 0.11);
  assert.ok(constellationLinkOpacity(CONSTELLATION_GROUP_LINK_DISTANCE - 1, true) < 0.001);
  assert.ok(constellationLinkOpacity(CONSTELLATION_MAX_LINK_DISTANCE - 1, false) < 0.001);
  assert.equal(constellationLinkOpacity(CONSTELLATION_MAX_LINK_DISTANCE, false), 0);
  const near = constellationLinkOpacity(20, true);
  const far = constellationLinkOpacity(70, true);
  assert.ok(near > far);
});

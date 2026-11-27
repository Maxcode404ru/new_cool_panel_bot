import assert from "node:assert/strict";
import test from "node:test";
import { starCountForViewport, starSpriteRadius } from "./starfield.ts";

test("starfield keeps the reference desktop count", () => {
  assert.equal(starCountForViewport(1440, 900), 180);
});

test("starfield scales star count with viewport area", () => {
  const desktop = starCountForViewport(1440, 900);
  const miniApp = starCountForViewport(390, 844);

  assert.ok(miniApp < desktop);
  assert.ok(Math.abs(desktop / (1440 * 900) - miniApp / (390 * 844)) < 0.00001);
});

test("starfield keeps a usable bounded count for extreme viewports", () => {
  assert.equal(starCountForViewport(1, 1), 24);
  assert.equal(starCountForViewport(10000, 10000), 480);
});

test("starfield sprite radius is quantized to a small shared cache", () => {
  assert.equal(starSpriteRadius(0.25), 0.3);
  assert.equal(starSpriteRadius(1.54), 1.5);
  assert.equal(starSpriteRadius(0.01), 0.1);
  const radii = new Set(Array.from({ length: 1000 }, (_, i) => starSpriteRadius(0.25 + (i / 1000) * 1.3)));
  assert.ok(radii.size <= 14);
});

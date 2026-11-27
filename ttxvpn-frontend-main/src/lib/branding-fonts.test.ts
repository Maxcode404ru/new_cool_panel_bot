import assert from "node:assert/strict";
import test from "node:test";
import {
  SITE_FONT_FALLBACK_FAMILY,
  SITE_FONT_FAMILY,
  SITE_FONT_STACK,
  siteCanvasFont,
} from "./branding-fonts.ts";

test("site font stack keeps the branded font before the glyph fallback", () => {
  assert.equal(SITE_FONT_STACK, `${SITE_FONT_FAMILY}, ${SITE_FONT_FALLBACK_FAMILY}, system-ui, sans-serif`);
  assert.ok(SITE_FONT_STACK.indexOf(SITE_FONT_FAMILY) < SITE_FONT_STACK.indexOf(SITE_FONT_FALLBACK_FAMILY));
  assert.ok(SITE_FONT_STACK.endsWith("system-ui, sans-serif"));
});

test("canvas fonts use the same per-character fallback stack", () => {
  assert.equal(siteCanvasFont(13), `13px ${SITE_FONT_STACK}`);
  assert.match(siteCanvasFont(48), /"Site Font", "Geist Fallback", system-ui/);
});

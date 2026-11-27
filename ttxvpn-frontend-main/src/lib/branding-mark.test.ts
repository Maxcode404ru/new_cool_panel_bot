import assert from "node:assert/strict";
import test from "node:test";
import { brandingFaviconSvg } from "./branding-mark.ts";

test("favicon SVG uses the first letter, validated accent and safe markup", () => {
  const svg = brandingFaviconSvg("VPN <Project>", "#ABCDEF");

  assert.match(svg, />V<\/text>/);
  assert.match(svg, /aria-label="VPN &lt;Project&gt;"/);
  assert.match(svg, /stroke="#abcdef"/);
  assert.match(svg, /prefers-color-scheme: light/);
  assert.doesNotMatch(svg, /<Project>/);
});

test("favicon SVG falls back for an invalid accent", () => {
  const svg = brandingFaviconSvg("Проект", "javascript:alert(1)");
  assert.match(svg, /stroke="#dc2626"/);
  assert.match(svg, />П<\/text>/);
});

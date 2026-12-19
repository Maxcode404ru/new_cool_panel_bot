import { brandingInitial, normalizeBrandingHexColor } from "./branding-appearance.ts";

function escapeXml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&apos;");
}

/**
 * A same-origin favicon built from the configured name and accent. The SVG
 * follows the operating-system theme without requiring a second image request.
 */
export function brandingFaviconSvg(name: string, accent: string): string {
  const initial = escapeXml(brandingInitial(name));
  const accentColor = normalizeBrandingHexColor(accent, "#dc2626");
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="${escapeXml(name)}">
<style>
  .plate { fill: #0a0a0a; }
  .initial { fill: #ffffff; }
  @media (prefers-color-scheme: light) {
    .plate { fill: #f7f7f5; }
    .initial { fill: #111111; }
  }
</style>
<rect class="plate" x="2" y="2" width="60" height="60" rx="12"/>
<rect x="3" y="3" width="58" height="58" rx="11" fill="none" stroke="${accentColor}" stroke-width="2"/>
<text class="initial" x="32" y="33" text-anchor="middle" dominant-baseline="central" font-family="Arial, Helvetica, sans-serif" font-size="34" font-weight="700">${initial}</text>
</svg>`;
}

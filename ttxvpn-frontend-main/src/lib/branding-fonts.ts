export const SITE_FONT_FAMILY = '"Site Font"';
export const SITE_FONT_FALLBACK_FAMILY = '"Geist Fallback"';

/**
 * CSS and canvas share the same per-character fallback: when the selected
 * Geist variant or a custom WOFF2 has no glyph for a character, the browser
 * takes that character from Geist Sans before falling back to the system font.
 */
export const SITE_FONT_STACK =
  `${SITE_FONT_FAMILY}, ${SITE_FONT_FALLBACK_FAMILY}, system-ui, sans-serif`;

export function siteCanvasFont(sizePx: number): string {
  return `${sizePx}px ${SITE_FONT_STACK}`;
}

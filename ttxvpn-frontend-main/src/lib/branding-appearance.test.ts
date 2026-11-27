import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_BRANDING_ACCENTS,
  DEFAULT_BRANDING_APPEARANCE,
  brandingAppearanceSupported,
  brandingInitial,
  brandingTokenStyle,
  normalizeBrandingHexColor,
  effectivePublicBrandName,
  parseBrandingAdminSnapshot,
  parseBrandingAppearance,
  safeCustomFontName,
  safeRevision,
} from "./branding-appearance.ts";

test("branding defaults follow the approved appearance contract", () => {
  assert.equal(DEFAULT_BRANDING_APPEARANCE.theme, "auto");
  assert.equal(DEFAULT_BRANDING_APPEARANCE.background, "off");
  assert.equal(DEFAULT_BRANDING_APPEARANCE.font, "geist-sans");
  assert.equal(DEFAULT_BRANDING_APPEARANCE.accent, "#7f1d1d");
  assert.equal(DEFAULT_BRANDING_APPEARANCE.accentMid, "#670000");
  assert.equal(DEFAULT_BRANDING_APPEARANCE.accentBright, "#dc2626");
});

test("branding parser keeps valid fields and defaults each invalid field", () => {
  const parsed = parseBrandingAppearance({
    theme: "light",
    background: "constellation",
    accent_color: "#AABBCC",
    accent_mid_color: "red",
    accent_bright_color: "#123456",
    font: "custom",
    custom_font_revision: 4,
    custom_font_name: " Studio Sans ",
  });

  assert.deepEqual(parsed, {
    theme: "light",
    background: "constellation",
    accent: "#aabbcc",
    accentMid: DEFAULT_BRANDING_ACCENTS.accentMid,
    accentBright: "#123456",
    font: "custom",
    customFontRevision: 4,
    customFontName: "Studio Sans",
  });
});

test("branding parser is safe for missing and malformed payloads", () => {
  assert.deepEqual(parseBrandingAppearance({}), DEFAULT_BRANDING_APPEARANCE);
  assert.deepEqual(
    parseBrandingAppearance({
      theme: "neon",
      background: 42,
      accent_color: "url(javascript:alert(1))",
      font: "comic-sans",
      custom_font_revision: -3,
      custom_font_name: "line\nbreak",
    }),
    DEFAULT_BRANDING_APPEARANCE,
  );
});

test("branding appearance support requires the complete additive contract", () => {
  const complete = {
    theme: "dark",
    background: "starfield",
    accent_color: "#7f1d1d",
    accent_mid_color: "#670000",
    accent_bright_color: "#dc2626",
    font: "geist-mono",
    custom_font_revision: null,
  };

  assert.equal(brandingAppearanceSupported(complete), true);
  assert.equal(brandingAppearanceSupported({ ...complete, theme: undefined }), false);
  assert.equal(brandingAppearanceSupported({ ...complete, font: "unknown" }), false);
  assert.equal(brandingAppearanceSupported({ ...complete, custom_font_revision: undefined }), false);
  assert.equal(brandingAppearanceSupported({}), false);
});

test("branding tokens use only validated colors", () => {
  const style = brandingTokenStyle({
    ...DEFAULT_BRANDING_APPEARANCE,
    accent: "#112233",
    accentMid: "nope",
    accentBright: "#ABCDEF",
  });

  assert.equal(style["--color-accent"], "#112233");
  assert.equal(style["--color-accent-mid"], "#670000");
  assert.equal(style["--color-accent-bright"], "#abcdef");
  assert.match(style["--background-image-gradient-accent"], /#112233.*#abcdef/);
});

test("hex color normalization is strict", () => {
  assert.equal(normalizeBrandingHexColor("#A1B2C3", "#000000"), "#a1b2c3");
  assert.equal(normalizeBrandingHexColor(" #a1b2c3 ", "#000000"), "#a1b2c3");
  assert.equal(normalizeBrandingHexColor("#abc", "#000000"), "#000000");
  assert.equal(normalizeBrandingHexColor("#a1b2c3ff", "#000000"), "#000000");
  assert.equal(normalizeBrandingHexColor(null, "#000000"), "#000000");
});

test("custom font metadata is conservative", () => {
  assert.equal(safeRevision(3), 3);
  assert.equal(safeRevision(0), null);
  assert.equal(safeRevision(1.5), null);
  assert.equal(safeRevision("3"), null);
  assert.equal(safeCustomFontName("  Brand Sans  "), "Brand Sans");
  assert.equal(safeCustomFontName("  "), null);
  assert.equal(safeCustomFontName("x".repeat(121)), null);
  assert.equal(safeCustomFontName("bad\u0000name"), null);
});

test("branding monogram takes the first letter of the project name", () => {
  assert.equal(brandingInitial("Prisma VPN"), "P");
  assert.equal(brandingInitial("  vpn project"), "V");
  assert.equal(brandingInitial("Проект"), "П");
  assert.equal(brandingInitial(""), "V");
  assert.equal(brandingInitial("   "), "V");
  assert.equal(brandingInitial("[DEV] VPN"), "D");
  assert.equal(brandingInitial("🔥 VPN"), "V");
});

test("admin branding snapshot normalizes identity and reports appearance support", () => {
  const snapshot = parseBrandingAdminSnapshot({
    name: "  Prisma VPN  ",
    logo_source_url: "https://images.example/logo.png",
    logo_revision: 7,
    updated_at: "2026-11-22T10:00:00Z",
    theme: "light",
    background: "constellation",
    accent_color: "#112233",
    accent_mid_color: "#445566",
    accent_bright_color: "#778899",
    font: "custom",
    custom_font_revision: 2,
    custom_font_name: "Studio Sans",
  });

  assert.equal(snapshot.name, "Prisma VPN");
  assert.equal(snapshot.logo_source_url, "https://images.example/logo.png");
  assert.equal(snapshot.logo_revision, 7);
  assert.equal(snapshot.theme, "light");
  assert.equal(snapshot.background, "constellation");
  assert.equal(snapshot.accentMid, "#445566");
  assert.equal(snapshot.customFontRevision, 2);
  assert.equal(snapshot.appearance_supported, true);

  const legacy = parseBrandingAdminSnapshot({ name: "TWENTUR VPN", logo_revision: null });
  assert.equal(legacy.name, "Prisma VPN");
  assert.equal(legacy.theme, "auto");
  assert.equal(legacy.background, "off");
  assert.equal(legacy.appearance_supported, false);
  assert.equal(effectivePublicBrandName("TWENTUR VPN", false), "Prisma VPN");
  assert.equal(effectivePublicBrandName("TWENTUR VPN", true), "TWENTUR VPN");
  assert.equal(effectivePublicBrandName("VPN PROJECT", true), "Prisma VPN");
  const camel = parseBrandingAdminSnapshot({
    name: "Prisma VPN",
    logo_source_url: null,
    logo_revision: 4,
    updated_at: null,
    theme: "dark",
    background: "starfield",
    accent: "#112233",
    accentMid: "#445566",
    accentBright: "#778899",
    font: "geist-serif",
    customFontRevision: 5,
    customFontName: "Studio Sans",
    appearance_supported: true,
  });
  assert.equal(camel.theme, "dark");
  assert.equal(camel.background, "starfield");
  assert.equal(camel.accent, "#112233");
  assert.equal(camel.accentBright, "#778899");
  assert.equal(camel.font, "geist-serif");
  assert.equal(camel.customFontRevision, 5);
  assert.equal(camel.appearance_supported, true);
});

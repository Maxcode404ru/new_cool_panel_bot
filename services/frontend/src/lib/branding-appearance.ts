export const DEFAULT_BRANDING_NAME = "Prisma VPN";
const LEGACY_DEFAULT_BRANDING_NAME = "TWENTUR VPN";

export const BRANDING_THEMES = ["auto", "light", "dark"] as const;
export type BrandingTheme = (typeof BRANDING_THEMES)[number];

export const BRANDING_BACKGROUNDS = ["off", "starfield", "constellation"] as const;
export type BrandingBackground = (typeof BRANDING_BACKGROUNDS)[number];

export const BRANDING_FONTS = [
  { value: "geist-sans", label: "Geist Sans" },
  { value: "geist-mono", label: "Geist Mono" },
  { value: "geist-serif", label: "Geist Serif" },
  { value: "geist-pixel", label: "Geist Pixel" },
  { value: "custom", label: "Custom" },
] as const;
export type BrandingFont = (typeof BRANDING_FONTS)[number]["value"];

export const DEFAULT_BRANDING_ACCENTS = {
  accent: "#7f1d1d",
  accentMid: "#670000",
  accentBright: "#dc2626",
} as const;

export interface BrandingAccents {
  accent: string;
  accentMid: string;
  accentBright: string;
}

export interface BrandingAppearance extends BrandingAccents {
  theme: BrandingTheme;
  background: BrandingBackground;
  font: BrandingFont;
  customFontRevision: number | null;
  customFontName: string | null;
}

export const DEFAULT_BRANDING_APPEARANCE: BrandingAppearance = {
  theme: "auto",
  background: "off",
  ...DEFAULT_BRANDING_ACCENTS,
  font: "geist-sans",
  customFontRevision: null,
  customFontName: null,
};

export const BRANDING_HEX_COLOR = /^#[0-9a-f]{6}$/i;
const MAX_CUSTOM_FONT_NAME_LENGTH = 120;

function isOneOf<T extends string>(options: readonly T[], value: unknown): value is T {
  return typeof value === "string" && (options as readonly string[]).includes(value);
}

export function isBrandingTheme(value: unknown): value is BrandingTheme {
  return isOneOf(BRANDING_THEMES, value);
}

export function isBrandingBackground(value: unknown): value is BrandingBackground {
  return isOneOf(BRANDING_BACKGROUNDS, value);
}

export function isBrandingFont(value: unknown): value is BrandingFont {
  return isOneOf(BRANDING_FONTS.map((font) => font.value), value);
}

export function normalizeBrandingHexColor(value: unknown, fallback: string): string {
  return typeof value === "string" && BRANDING_HEX_COLOR.test(value.trim())
    ? value.trim().toLowerCase()
    : fallback;
}

export function safeCustomFontName(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const name = value.trim();
  if (!name || name.length > MAX_CUSTOM_FONT_NAME_LENGTH) return null;
  if (/[\u0000-\u001f\u007f]/u.test(name)) return null;
  return name;
}

export function safeRevision(value: unknown): number | null {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : null;
}

/**
 * Accepts the public or admin branding payload and keeps each valid appearance
 * field independently. A missing or malformed field falls back to the documented
 * default, so an older backend keeps serving a usable site.
 */
export function parseBrandingAppearance(data: Record<string, unknown>): BrandingAppearance {
  const font = isBrandingFont(data.font) ? data.font : DEFAULT_BRANDING_APPEARANCE.font;
  return {
    theme: isBrandingTheme(data.theme) ? data.theme : DEFAULT_BRANDING_APPEARANCE.theme,
    background: isBrandingBackground(data.background)
      ? data.background
      : DEFAULT_BRANDING_APPEARANCE.background,
    accent: normalizeBrandingHexColor(data.accent_color, DEFAULT_BRANDING_ACCENTS.accent),
    accentMid: normalizeBrandingHexColor(data.accent_mid_color, DEFAULT_BRANDING_ACCENTS.accentMid),
    accentBright: normalizeBrandingHexColor(data.accent_bright_color, DEFAULT_BRANDING_ACCENTS.accentBright),
    font,
    customFontRevision: safeRevision(data.custom_font_revision),
    customFontName: safeCustomFontName(data.custom_font_name),
  };
}

/**
 * The whole appearance group is enabled only when the backend answered with
 * every contract field. This prevents an older backend from silently ignoring
 * a PATCH that changes only appearance values.
 */
export function brandingAppearanceSupported(data: Record<string, unknown>): boolean {
  return isBrandingTheme(data.theme)
    && isBrandingBackground(data.background)
    && typeof data.accent_color === "string"
    && typeof data.accent_mid_color === "string"
    && typeof data.accent_bright_color === "string"
    && isBrandingFont(data.font)
    && Object.hasOwn(data, "custom_font_revision")
    && data.custom_font_revision !== undefined;
}

export function brandingTokenStyle(appearance: BrandingAppearance): Record<string, string> {
  const accent = normalizeBrandingHexColor(appearance.accent, DEFAULT_BRANDING_ACCENTS.accent);
  const accentMid = normalizeBrandingHexColor(appearance.accentMid, DEFAULT_BRANDING_ACCENTS.accentMid);
  const accentBright = normalizeBrandingHexColor(
    appearance.accentBright,
    DEFAULT_BRANDING_ACCENTS.accentBright,
  );
  return {
    "--color-accent": accent,
    "--color-accent-mid": accentMid,
    "--color-accent-bright": accentBright,
    "--background-image-gradient-accent": `linear-gradient(135deg, ${accent}, ${accentBright})`,
    "--background-image-gradient-accent-text": `linear-gradient(135deg, ${accentBright}, color-mix(in srgb, ${accentBright} 62%, white))`,
  };
}

export function brandingInitial(name: string): string {
  const characters = Array.from(name.trim());
  const first = characters.find((character) => /[\p{L}\p{N}]/u.test(character)) ?? characters[0];
  return first ? first.toUpperCase() : "V";
}

export interface BrandingAdminSnapshot extends BrandingAppearance {
  name: string;
  logo_source_url: string | null;
  logo_revision: number | null;
  updated_at: string | null;
  appearance_supported: boolean;
}

function safeBrandName(value: unknown, appearanceSupported: boolean): string {
  if (typeof value !== "string") return DEFAULT_BRANDING_NAME;
  const name = value.trim();
  if (
    name.length === 0
    || name.length > 80
    || /[\u0000-\u001f\u007f]/u.test(name)
  ) {
    return DEFAULT_BRANDING_NAME;
  }
  // The appearance group is the compatibility marker for the new contract.
  // An older backend still stores only the legacy default, so the frontend
  // adopts the renamed default until the backend migration runs.
  return !appearanceSupported && name === LEGACY_DEFAULT_BRANDING_NAME
    ? DEFAULT_BRANDING_NAME
    : name;
}

function appearanceFromAdminSnapshot(data: Record<string, unknown>): BrandingAppearance {
  return {
    theme: isBrandingTheme(data.theme) ? data.theme : DEFAULT_BRANDING_APPEARANCE.theme,
    background: isBrandingBackground(data.background)
      ? data.background
      : DEFAULT_BRANDING_APPEARANCE.background,
    accent: normalizeBrandingHexColor(data.accent, DEFAULT_BRANDING_ACCENTS.accent),
    accentMid: normalizeBrandingHexColor(data.accentMid, DEFAULT_BRANDING_ACCENTS.accentMid),
    accentBright: normalizeBrandingHexColor(data.accentBright, DEFAULT_BRANDING_ACCENTS.accentBright),
    font: isBrandingFont(data.font) ? data.font : DEFAULT_BRANDING_APPEARANCE.font,
    customFontRevision: safeRevision(data.customFontRevision),
    customFontName: safeCustomFontName(data.customFontName),
  };
}

/**
 * Accepts both the backend's snake_case payload and the normalized camelCase
 * snapshot returned by the same-origin admin proxy.
 */
export function parseBrandingAdminSnapshot(data: Record<string, unknown>): BrandingAdminSnapshot {
  const normalizedShape = typeof data.appearance_supported === "boolean" && typeof data.accent === "string";
  const appearanceSupported = normalizedShape
    ? data.appearance_supported === true
    : brandingAppearanceSupported(data);
  return {
    ...(normalizedShape ? appearanceFromAdminSnapshot(data) : parseBrandingAppearance(data)),
    name: safeBrandName(data.name, appearanceSupported),
    logo_source_url: typeof data.logo_source_url === "string" && data.logo_source_url.length <= 2048
      ? data.logo_source_url
      : null,
    logo_revision: safeRevision(data.logo_revision),
    updated_at: typeof data.updated_at === "string" ? data.updated_at : null,
    appearance_supported: appearanceSupported,
  };
}

export function effectivePublicBrandName(value: string, appearanceSupported: boolean): string {
  return safeBrandName(value, appearanceSupported);
}

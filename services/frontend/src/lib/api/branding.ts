import "server-only";

import { cache } from "react";
import { BackendError, backendFetch, readErrorDetailUnknown } from "./client";
import { safeTelegramContactUrl } from "@/lib/contact-links";
import {
  DEFAULT_BRANDING_APPEARANCE,
  DEFAULT_BRANDING_NAME,
  brandingAppearanceSupported,
  effectivePublicBrandName,
  parseBrandingAppearance,
  type BrandingAppearance,
} from "@/lib/branding-appearance";

export interface PublicBranding extends BrandingAppearance {
  name: string;
  logo_url: string | null;
  logo_revision: number | null;
  custom_font_url: string | null;
  support_url: string | null;
  news_channel_url: string | null;
}

export const DEFAULT_BRANDING: PublicBranding = {
  ...DEFAULT_BRANDING_APPEARANCE,
  name: DEFAULT_BRANDING_NAME,
  logo_url: null,
  logo_revision: null,
  custom_font_url: null,
  support_url: null,
  news_channel_url: null,
};

function safeBrandingAssetPath(
  value: unknown,
  expectedRevision: number,
  expectedPath: "/api/branding/logo" | "/api/branding/font",
): string | null {
  if (typeof value !== "string" || !value.startsWith(expectedPath)) return null;
  try {
    const url = new URL(value, "https://frontend.invalid");
    if (url.origin !== "https://frontend.invalid" || url.pathname !== expectedPath) return null;
    const revision = url.searchParams.get("revision");
    if (!revision || revision !== String(expectedRevision) || !/^\d+$/.test(revision)) return null;
    return `${url.pathname}?revision=${encodeURIComponent(revision)}`;
  } catch {
    return null;
  }
}

async function requestPublicBranding(): Promise<PublicBranding> {
  const response = await backendFetch("/branding", { method: "GET" });
  if (!response.ok) {
    throw new BackendError(response.status, "Failed to fetch project branding", await readErrorDetailUnknown(response));
  }

  const body: unknown = await response.json();
  if (!body || typeof body !== "object") return DEFAULT_BRANDING;
  const data = body as Record<string, unknown>;
  const nameValue = typeof data.name === "string" ? data.name.trim() : "";
  const name = effectivePublicBrandName(nameValue, brandingAppearanceSupported(data));
  const revisionValue = data.logo_revision;
  const revision = typeof revisionValue === "number" && Number.isSafeInteger(revisionValue) && revisionValue > 0
    ? revisionValue
    : null;
  const appearance = parseBrandingAppearance(data);
  const customFontUrl = appearance.font === "custom" && appearance.customFontRevision !== null
    ? safeBrandingAssetPath(data.custom_font_url, appearance.customFontRevision, "/api/branding/font")
    : null;

  return {
    name,
    logo_url: revision === null ? null : safeBrandingAssetPath(data.logo_url, revision, "/api/branding/logo"),
    logo_revision: revision,
    support_url: safeTelegramContactUrl(data.support_url),
    news_channel_url: safeTelegramContactUrl(data.news_channel_url),
    ...appearance,
    font: appearance.font === "custom" && customFontUrl === null ? "geist-sans" : appearance.font,
    custom_font_url: customFontUrl,
  };
}

/** Request-scoped public settings only; never persisted by Next's data cache. */
export const fetchPublicBranding = cache(async (): Promise<PublicBranding> => {
  try {
    return await requestPublicBranding();
  } catch {
    // Keep the documented defaults visible while the backend is unavailable or
    // an older backend has not shipped the additive appearance contract yet.
    return DEFAULT_BRANDING;
  }
});

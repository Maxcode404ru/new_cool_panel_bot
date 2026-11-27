const UNSAFE_PROTOCOLS = new Set([
  "about:",
  "blob:",
  "chrome:",
  "chrome-extension:",
  "data:",
  "file:",
  "javascript:",
  "resource:",
  "vbscript:",
  "view-source:",
]);

const NATIVE_CLIENT_NAMES: Record<string, string> = {
  clash: "Clash",
  "clash-meta": "Clash Meta",
  flclashx: "FlClashX",
  happ: "Happ",
  incy: "Incy",
  nekobox: "NekoBox",
  nekoray: "NekoRay",
  quantumult: "Quantumult X",
  shadowrocket: "Shadowrocket",
  singbox: "sing-box",
  stash: "Stash",
  surge: "Surge",
  v2box: "v2box",
  v2rayng: "v2rayNG",
  v2raytun: "v2rayTun",
};

export function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

export function asRecordList(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.map(asRecord).filter((item): item is Record<string, unknown> => item !== null) : [];
}

function normalizedPlatformKey(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]/g, "");
}

function matchesPlatformKey(key: string, aliases: string[]): boolean {
  const normalized = normalizedPlatformKey(key);
  return aliases.some((alias) => normalized === alias || normalized.startsWith(alias) || normalized.includes(alias));
}

/**
 * Pick a Remnawave platform key from the request/browser User-Agent.
 * Remnawave controls the actual key names, so aliases intentionally match
 * common spellings instead of returning a hard-coded platform identifier.
 */
export function detectConnectionPlatform(platformKeys: string[], userAgent: string | null | undefined): string | null {
  if (!userAgent || platformKeys.length === 0) return null;
  const ua = userAgent.toLowerCase();
  const candidates: Array<{ test: RegExp; aliases: string[] }> = [
    { test: /iphone|ipad|ipod|ios|macintosh.*mobile|mac os x.*mobile/i, aliases: ["ios", "iphone", "ipad", "ipod", "apple"] },
    { test: /android[\s-]*(?:tv|television)|smart-?tv|tizen|webos/i, aliases: ["androidtv", "smarttv", "tv", "television"] },
    { test: /android/i, aliases: ["android"] },
    { test: /windows phone/i, aliases: ["windows", "winphone", "phone"] },
    { test: /windows nt|win32|win64/i, aliases: ["windows", "win"] },
    { test: /cros/i, aliases: ["chromeos", "chromebook", "chrome"] },
    { test: /macintosh|mac os x|macos/i, aliases: ["macos", "mac", "osx", "apple"] },
    { test: /linux|x11|ubuntu|debian/i, aliases: ["linux", "ubuntu", "debian"] },
  ];

  for (const candidate of candidates) {
    if (!candidate.test.test(ua)) continue;
    const match = platformKeys.find((key) => matchesPlatformKey(key, candidate.aliases));
    if (match) return match;
  }
  return null;
}

export function localizedValue(value: unknown, locale: string, fallbackLocales = ["en", "ru"]): string {
  if (typeof value === "string") return value;
  const values = asRecord(value);
  if (!values) return "";

  for (const key of [locale, ...fallbackLocales]) {
    if (typeof values[key] === "string" && values[key]) return values[key] as string;
  }
  const first = Object.values(values).find((item): item is string => typeof item === "string" && item.length > 0);
  return first ?? "";
}

export function replaceConnectionTemplates(
  link: string,
  subscriptionUrl: string | null,
  subscriptionUsername: string | null
): string {
  return link
    .replaceAll("{{SUBSCRIPTION_LINK}}", subscriptionUrl ?? "")
    .replaceAll("{{USERNAME}}", subscriptionUsername ?? "");
}

export function safeConnectionLink(
  rawLink: unknown,
  type: unknown,
  subscriptionUrl: string | null,
  subscriptionUsername: string | null
): string | null {
  if (typeof rawLink !== "string") return null;
  if (String(type).toLowerCase() === "subscriptionlink" && !subscriptionUrl) return null;

  const link = replaceConnectionTemplates(rawLink.trim(), subscriptionUrl, subscriptionUsername);
  if (!link || link.startsWith("//") || !/^[a-z][a-z\d+.-]*:/i.test(link)) return null;

  try {
    const parsed = new URL(link);
    const protocol = parsed.protocol.toLowerCase();
    if (UNSAFE_PROTOCOLS.has(protocol)) return null;
    if (String(type).toLowerCase() === "external" && protocol !== "http:" && protocol !== "https:") return null;
    if (protocol === "http:" || protocol === "https:") return parsed.href;
  } catch {
    return null;
  }

  return link;
}

export function isNativeConnectionLink(link: string): boolean {
  try {
    const protocol = new URL(link).protocol.toLowerCase();
    return protocol !== "http:" && protocol !== "https:";
  } catch {
    return false;
  }
}

export function safeNativeConnectionLink(rawLink: unknown): string | null {
  const link = safeConnectionLink(rawLink, "app", null, null);
  return link && isNativeConnectionLink(link) ? link : null;
}

export function nativeConnectionClientName(link: string): string | null {
  try {
    const protocol = new URL(link).protocol.slice(0, -1).toLowerCase();
    if (!protocol) return null;
    return NATIVE_CLIENT_NAMES[protocol]
      ?? protocol.replace(/[-_]+/g, " ").replace(/\b\w/g, (character) => character.toUpperCase());
  } catch {
    return null;
  }
}

/**
 * Convert a trusted-by-Remnawave SVG icon into a data image after removing
 * active SVG features. The result is used as an <img>, never injected as HTML.
 */
export function safeSvgDataUri(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const source = value.trim();
  if (!/^<svg(?:\s|>)/i.test(source)) return null;

  const safeSvg = source
    .replace(/<(?:script|foreignObject|iframe|object|embed|audio|video|style)\b[\s\S]*?<\/(?:script|foreignObject|iframe|object|embed|audio|video|style)\s*>/gi, "")
    .replace(/<\/?(?:script|foreignObject|iframe|object|embed|audio|video|style)\b[^>]*>/gi, "")
    .replace(/<(?:animate|animateMotion|animateTransform|set|mpath)\b[^>]*\/?\s*>/gi, "")
    .replace(/<use\b[^>]*>/gi, "")
    .replace(/\s+on[a-z\d:_-]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "")
    .replace(/\s+(?:href|xlink:href|src)\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "")
    .replace(/\s+style\s*=\s*(?:"[^"]*"|'[^']*')/gi, "")
    .replace(/\s+[a-z:_-]+\s*=\s*(?:"[^"]*url\([^)]*\)[^"]*"|'[^']*url\([^)]*\)[^']*')/gi, "");

  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(safeSvg)}`;
}

import type { Locale } from "@/lib/i18n";

export const PLATEGA_METHOD_IDS: Record<string, number> = {
  sbp: 2,
  card_mir: 11,
  crypto: 13,
};

function canonicalKeyLabel(value: string): string {
  return value.trim().replace(/_/g, " ").toUpperCase();
}

/**
 * Public method label: the admin-configured name for the interface locale
 * first, then the canonical backend label, then the key. An empty or missing
 * locale name never falls through to the other locale.
 */
export function publicPaymentMethodLabel(
  method: {
    display_name?: string | null;
    display_name_ru?: string | null;
    display_name_en?: string | null;
    method_key?: string | null;
  },
  lang: Locale,
): string {
  const localized = (lang === "ru" ? method.display_name_ru : method.display_name_en)?.trim();
  if (localized) return localized;
  const displayName = method.display_name?.trim();
  if (displayName) return displayName;
  const methodKey = method.method_key?.trim();
  return methodKey ? canonicalKeyLabel(methodKey) : "";
}

/** History and admin responses carry the canonical label next to the stored key. */
export function paymentMethodDisplayLabel(
  displayName: string | null | undefined,
  methodKey: string | null | undefined,
): string | null {
  const label = displayName?.trim();
  if (label) return label;
  const key = methodKey?.trim();
  return key ? canonicalKeyLabel(key) : null;
}

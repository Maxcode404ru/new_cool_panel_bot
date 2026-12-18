export const ANORE_API_KEY_PREFIX = "an_";

/** Anore Shop ID: positive signed 32-bit integer or an empty clearing value. */
export function parseAnoreShopId(value: string): number | null | undefined {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (!/^\d+$/.test(trimmed)) return undefined;
  const id = Number(trimmed);
  return Number.isSafeInteger(id) && id > 0 && id <= 2147483647 ? id : undefined;
}

/** Anore API keys use the `an_` prefix; an empty value clears the stored key. */
export function isAnoreApiKeyInput(value: string): boolean {
  return value === "" || (value.length <= 4096 && value.startsWith(ANORE_API_KEY_PREFIX) && /^[\x00-\x7F]*$/.test(value) && !/\s/.test(value));
}

/** The webhook secret is opaque ASCII without whitespace; an empty value clears it. */
export function isAnoreWebhookSecretInput(value: string): boolean {
  return value === "" || (value.length <= 4096 && /^[\x00-\x7F]*$/.test(value) && value.trim() !== "" && !/\s/.test(value));
}

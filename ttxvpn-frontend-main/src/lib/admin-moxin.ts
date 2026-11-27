export const MOXIN_DEFAULT_PAYMENT_TIMEOUT_MINUTES = 60;
export const MOXIN_MIN_PAYMENT_TIMEOUT_MINUTES = 5;
export const MOXIN_MAX_PAYMENT_TIMEOUT_MINUTES = 10080;

export function parseMoxinShopId(value: string): number | null | undefined {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (!/^\d+$/.test(trimmed)) return undefined;
  const id = Number(trimmed);
  return Number.isSafeInteger(id) && id > 0 && id <= 2147483647 ? id : undefined;
}

/** Empty resets to the backend default (null); undefined means invalid input. */
export function parseMoxinPaymentTimeout(value: string): number | null | undefined {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (!/^\d+$/.test(trimmed)) return undefined;
  const minutes = Number(trimmed);
  return minutes >= MOXIN_MIN_PAYMENT_TIMEOUT_MINUTES && minutes <= MOXIN_MAX_PAYMENT_TIMEOUT_MINUTES ? minutes : undefined;
}

/** Backend `ready` is authoritative: cash mode is ready without account keys. */
export function isMoxinConfigured(provider: {
  ready?: boolean | null;
  shop_id: number | null;
  api_key_configured: boolean;
  public_key_configured: boolean;
  webhook_secret_configured: boolean;
}): boolean {
  if (typeof provider.ready === "boolean") return provider.ready;
  return provider.shop_id !== null && provider.shop_id > 0 && provider.api_key_configured &&
    provider.public_key_configured && provider.webhook_secret_configured;
}

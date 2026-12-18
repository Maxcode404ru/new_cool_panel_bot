import { MOXIN_DEFAULT_PAYMENT_TIMEOUT_MINUTES, MOXIN_MIN_PAYMENT_TIMEOUT_MINUTES } from "./admin-moxin.ts";

export const PAYMENT2328_DEFAULT_PAYMENT_TIMEOUT_MINUTES = MOXIN_DEFAULT_PAYMENT_TIMEOUT_MINUTES;
export const PAYMENT2328_MAX_PAYMENT_TIMEOUT_MINUTES = 1440;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Empty resets to the backend default (null); undefined means invalid input. */
export function parsePayment2328PaymentTimeout(value: string): number | null | undefined {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (!/^\d+$/.test(trimmed)) return undefined;
  const minutes = Number(trimmed);
  return minutes >= MOXIN_MIN_PAYMENT_TIMEOUT_MINUTES && minutes <= PAYMENT2328_MAX_PAYMENT_TIMEOUT_MINUTES ? minutes : undefined;
}

/** The write-only `merchant_id` is the 2328pay project UUID; an empty value clears it. */
export function isPayment2328ProjectUuidInput(value: string): boolean {
  return value === "" || UUID.test(value.trim());
}

/** API keys are sent unchanged: ASCII without whitespace; an empty value clears it. */
export function isPayment2328ApiKeyInput(value: string): boolean {
  return value === "" || /^[\x21-\x7e]{1,4096}$/.test(value);
}

const GIFT_CODE = /\bGIFT-[A-Z0-9]{14}\b/;

export function isGiftNotification(type: string): boolean {
  return type === "gift_purchased" || type === "gift_activated";
}

/** Refund notifications open the balance history where the credit is shown. */
export function isBalanceRefundNotification(type: string): boolean {
  return type === "gift_refunded" || type === "payment_refunded";
}

/** The canonical gift code from a backend notification message, if any. */
export function extractGiftCode(message: string | null | undefined): string | null {
  if (!message) return null;
  return message.match(GIFT_CODE)?.[0] ?? null;
}


export interface GiftDurationSource {
  duration_days?: number | null;
  /** Absent/null when the originally purchased catalog period was removed. */
  period_id?: number | null;
}

export interface GiftChangeDurationSource {
  duration_days?: number | null;
}

/** Paid gift duration comes from the gift/change payload, not an active catalog period. */
export function giftDurationDays(
  gift: GiftDurationSource,
  change?: GiftChangeDurationSource | null,
): number {
  const raw = change?.duration_days ?? gift.duration_days;
  if (typeof raw !== "number" || !Number.isFinite(raw) || raw <= 0) return 0;
  return Math.floor(raw);
}


export interface GiftActivationMetricsSource {
  duration_days?: number | null;
  device_addon_quantity?: number | null;
  resulting_device_addon_count?: number | null;
}

export interface GiftActivationMetrics {
  durationDays: number;
  deviceAddonQuantity: number;
  resultingDeviceAddonCount: number;
}

/** Current plan characteristics and paid gift entitlements come from the change payload. */
export function giftActivationMetrics(
  gift: GiftDurationSource,
  change: GiftActivationMetricsSource,
): GiftActivationMetrics {
  const normalize = (value: unknown) =>
    typeof value === "number" && Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
  return {
    durationDays: giftDurationDays(gift, change),
    deviceAddonQuantity: normalize(change.device_addon_quantity),
    resultingDeviceAddonCount: normalize(change.resulting_device_addon_count),
  };
}

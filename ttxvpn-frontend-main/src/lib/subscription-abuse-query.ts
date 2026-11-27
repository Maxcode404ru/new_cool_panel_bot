export type SubscriptionAbuseStatus =
  | "open"
  | "blocked"
  | "blocked_until"
  | "reissued"
  | "dismissed"
  | "resolved";

export type SubscriptionAbuseAction = "ban" | "ban_period" | "reissue" | "dismiss";

export type SubscriptionAbuseFilter = SubscriptionAbuseStatus | "all";

export const SUBSCRIPTION_ABUSE_STATUSES: readonly SubscriptionAbuseStatus[] = [
  "open",
  "blocked",
  "blocked_until",
  "reissued",
  "dismissed",
  "resolved",
];

export const SUBSCRIPTION_ABUSE_PATH = "/admin/security";
export const SUBSCRIPTION_ABUSE_SECTION = "anti-sharing";
export const DEFAULT_SUBSCRIPTION_ABUSE_STATUS: SubscriptionAbuseStatus = "open";

/** Unknown or missing statuses fall back to the open-alert view. */
export function parseSubscriptionAbuseStatus(raw: string | undefined): SubscriptionAbuseFilter {
  if (raw === "all" || raw === "") return "all";
  if (raw && (SUBSCRIPTION_ABUSE_STATUSES as readonly string[]).includes(raw)) {
    return raw as SubscriptionAbuseStatus;
  }
  return DEFAULT_SUBSCRIPTION_ABUSE_STATUS;
}

export function parseSubscriptionAbusePage(raw: string | undefined): number {
  const value = Math.floor(Number(raw));
  return Number.isFinite(value) && value > 0 ? value : 1;
}

/** Keeps the selected status and any workspace parameters in links. */
export function subscriptionAbuseHref(
  status: SubscriptionAbuseFilter,
  page: number,
  basePath = SUBSCRIPTION_ABUSE_PATH,
  extraParams: Record<string, string> = {},
): string {
  const params = new URLSearchParams(extraParams);
  params.set("status", status);
  params.set("page", String(Math.max(1, Math.floor(page) || 1)));
  return `${basePath}?${params.toString()}`;
}

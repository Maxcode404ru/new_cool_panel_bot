export const ADMIN_NOTIFICATION_EVENT_KEYS = [
  "startup",
  "subscription_purchase",
  "subscription_renewal",
  "trial_activated",
  "balance_topup",
  "ticket_created",
  "ticket_followup",
  "ticket_sla",
  "payment_failed",
] as const;

export const OPTIONAL_ADMIN_NOTIFICATION_EVENT_KEYS = ["payment_dispute"] as const;

export type AdminNotificationRequiredEventKey = (typeof ADMIN_NOTIFICATION_EVENT_KEYS)[number];
export type AdminNotificationOptionalEventKey = (typeof OPTIONAL_ADMIN_NOTIFICATION_EVENT_KEYS)[number];
export type AdminNotificationEventKey = AdminNotificationRequiredEventKey | AdminNotificationOptionalEventKey;
export type AdminNotificationEvents = Record<AdminNotificationRequiredEventKey, boolean>
  & Partial<Record<AdminNotificationOptionalEventKey, boolean>>;

export function visibleNotificationEventKeys(events: Partial<Record<string, boolean>>): AdminNotificationEventKey[] {
  const optional = OPTIONAL_ADMIN_NOTIFICATION_EVENT_KEYS.filter((key) => typeof events[key] === "boolean");
  return [...ADMIN_NOTIFICATION_EVENT_KEYS, ...optional];
}

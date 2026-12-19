export interface NotificationDisplaySource {
  type: string;
  message?: string | null;
}

export interface NotificationDisplayTranslations {
  gift_purchased: string;
  gift_activated: string;
  gift_refunded: string;
  payment_refunded: string;
  ticket_reply: string;
  privilege_changed: string;
  broadcast: string;
  generic: string;
}

export function notificationText(
  t: NotificationDisplayTranslations,
  notification: NotificationDisplaySource,
): string {
  if (notification.type === "gift_purchased") return notification.message?.trim() || t.gift_purchased;
  if (notification.type === "gift_activated") return notification.message?.trim() || t.gift_activated;
  if (notification.type === "gift_refunded") return notification.message?.trim() || t.gift_refunded;
  if (notification.type === "payment_refunded") return notification.message?.trim() || t.payment_refunded;
  if (notification.type === "ticket_reply") return t.ticket_reply;
  if (notification.type === "privilege_changed") return t.privilege_changed;
  if (notification.type === "broadcast") return t.broadcast;
  return t.generic;
}

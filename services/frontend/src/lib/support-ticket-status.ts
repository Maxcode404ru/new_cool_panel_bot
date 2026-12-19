export function hasPendingTicketReply(
  status: string,
  messages: ReadonlyArray<{ sender_type: string }>,
  expectedSender: "user" | "admin",
): boolean {
  return status === "open" && messages[messages.length - 1]?.sender_type === expectedSender;
}

export type TicketClosureLabelKey = "closed_by_admin" | "closed_by_auto" | "closed_by_user";

export function ticketClosureLabelKey(closedBy: string | null | undefined): TicketClosureLabelKey | null {
  if (!closedBy) return null;
  if (closedBy === "admin") return "closed_by_admin";
  if (closedBy === "auto") return "closed_by_auto";
  return "closed_by_user";
}

/** Failed, malformed or missing counts are treated as no indicator. */
export function normalizeAdminSupportPendingCount(value: unknown): number {
  if (!value || typeof value !== "object") return 0;
  const count = (value as { pending_count?: unknown }).pending_count;
  return typeof count === "number" && Number.isSafeInteger(count) && count > 0 ? count : 0;
}

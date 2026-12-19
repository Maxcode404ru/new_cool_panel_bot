import type { GiftHoldStatus } from "@/lib/subscription-display";

interface GiftHoldNoticeProps {
  status: GiftHoldStatus;
  message: string;
  className?: string;
}

/**
 * Explains a held gift on a subscription surface. `personal_period` is
 * informational; `gift_paused` is a warning. The message never identifies the
 * buyer or shows their balance.
 */
export function GiftHoldNotice({ status, message, className = "" }: GiftHoldNoticeProps) {
  return (
    <p
      role="note"
      data-gift-hold-status={status}
      className={`text-xs ${status === "gift_paused" ? "text-amber-500" : "text-muted-foreground"} ${className}`.trim()}
    >
      {message}
    </p>
  );
}

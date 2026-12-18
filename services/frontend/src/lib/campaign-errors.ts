export type CampaignErrorKey = "duplicate_label_error" | "validation_error" | "not_found_error";

const SAFE_CAMPAIGN_DETAIL = /^(?:campaign_[a-z0-9_]+|invalid_campaign_label)$/;

/**
 * Safe campaign error code from a backend detail. FastAPI request validation
 * puts `invalid_campaign_label` inside an error array, so the label message is
 * recognized there too instead of being dropped.
 */
export function safeCampaignDetail(detail: unknown): string | undefined {
  if (typeof detail === "string") return SAFE_CAMPAIGN_DETAIL.test(detail) ? detail : undefined;
  if (!Array.isArray(detail)) return undefined;
  for (const item of detail) {
    if (!item || typeof item !== "object") continue;
    const message = (item as { msg?: unknown }).msg;
    if (typeof message === "string" && message.includes("invalid_campaign_label")) {
      return "invalid_campaign_label";
    }
  }
  return undefined;
}

/**
 * Localized message key for an admin campaign API error. An unavailable label
 * may conflict with another campaign or a referral link; the backend owns the
 * availability check and the exact reason.
 */
export function campaignErrorKey(code: unknown): CampaignErrorKey | null {
  if (typeof code !== "string") return null;
  switch (code) {
    case "campaign_label_conflict":
      return "duplicate_label_error";
    case "campaign_name_invalid":
    case "campaign_bonus_invalid":
    case "campaign_label_invalid":
    case "invalid_campaign_label":
      return "validation_error";
    case "campaign_not_found":
      return "not_found_error";
    default:
      return null;
  }
}

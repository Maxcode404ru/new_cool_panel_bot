const CAMPAIGN_LABEL_PATTERN = /^[A-Za-z0-9_-]{1,62}$/;

export function normalizeCampaignLabel(value: string | undefined | null): string | null {
  if (typeof value !== "string") return null;
  const label = value.trim();
  return CAMPAIGN_LABEL_PATTERN.test(label) ? label.toLowerCase() : null;
}

export function isValidCampaignLabel(value: string | undefined | null): value is string {
  return normalizeCampaignLabel(value) !== null;
}

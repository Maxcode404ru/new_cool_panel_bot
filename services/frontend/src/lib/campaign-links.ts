/** Telegram campaign deep link: the label is the start payload, without the legacy `c_` prefix. */
export function campaignBotLink(
  botUsername: string | null | undefined,
  label: string | null | undefined,
): string | null {
  const bot = typeof botUsername === "string" ? botUsername.trim().replace(/^@/, "") : "";
  const value = typeof label === "string" ? label.trim() : "";
  if (!bot || !value) return null;
  return `https://t.me/${bot}?start=${encodeURIComponent(value)}`;
}

/** Website campaign link stays under `/c/<label>`. */
export function campaignWebLink(
  siteUrl: string | null | undefined,
  label: string | null | undefined,
): string | null {
  const base = typeof siteUrl === "string" ? siteUrl.trim().replace(/\/+$/, "") : "";
  const value = typeof label === "string" ? label.trim() : "";
  if (!base || !value) return null;
  return `${base}/c/${encodeURIComponent(value)}`;
}

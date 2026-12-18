function normalizeBotUsername(value: string | undefined): string | null {
  const username = value?.trim().replace(/^@+/, "");
  return username || null;
}

export function publicBotUsername(): string | null {
  return normalizeBotUsername(process.env.NEXT_PUBLIC_BOT_USERNAME);
}

export function telegramBotUrl(): string | null {
  const username = publicBotUsername();
  return username ? `https://t.me/${username}` : null;
}

/** Accept only a public HTTPS Telegram account or channel URL supplied by branding. */
export function safeTelegramContactUrl(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  try {
    const url = new URL(trimmed);
    if (
      url.protocol !== "https:"
      || url.username
      || url.password
      || url.hash
      || (url.hostname !== "t.me" && url.hostname !== "telegram.me")
      || url.pathname === "/"
    ) {
      return null;
    }
    return url.toString();
  } catch {
    return null;
  }
}

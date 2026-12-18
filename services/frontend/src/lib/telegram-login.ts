export type TelegramLoginSurface = "oauth" | "code";

export interface TelegramLoginSurfaceState {
  surface: TelegramLoginSurface;
  checking: boolean;
}

export function normalizeTelegramBotUsername(value: string | null | undefined): string | null {
  const username = value?.trim().replace(/^@+/, "") ?? "";
  return /^[A-Za-z0-9_]{5,32}$/.test(username) ? username : null;
}

export function publicTelegramLoginBotUsername(): string | null {
  return normalizeTelegramBotUsername(process.env.NEXT_PUBLIC_BOT_USERNAME);
}

export function buildTelegramLoginDeepLink(
  code: string,
  username: string | null | undefined
): string | null {
  const botUsername = normalizeTelegramBotUsername(username);
  const loginCode = code.trim();
  if (!botUsername || !loginCode) return null;
  return `https://t.me/${botUsername}?start=${encodeURIComponent(`login${loginCode}`)}`;
}

export function buildTelegramLoginCommand(code: string): string {
  const loginCode = code.trim();
  return loginCode ? `/login ${loginCode}` : "";
}

/**
 * OAuth stays the primary surface while Telegram may be reachable. The code
 * surface is used only when OAuth is unconfigured or the browser cannot reach
 * oauth.telegram.org. `checking` disables OAuth until the reachability probe
 * settles.
 */
export function resolveTelegramLoginSurface(
  available: boolean | null | undefined,
  reachable: boolean | null
): TelegramLoginSurfaceState {
  if (available === true && reachable !== false) {
    return { surface: "oauth", checking: reachable === null };
  }
  return { surface: "code", checking: false };
}

export function resolveTelegramProviderAvailability(
  providers: readonly { provider: string; available?: boolean }[] | null | undefined
): boolean | null {
  if (!providers) return null;
  const telegram = providers.find((provider) => provider.provider === "telegram");
  return telegram ? telegram.available === true : false;
}

export function shouldEnableTelegramLoginCode(input: {
  miniAppResolved: boolean;
  miniApp: boolean;
  surface: TelegramLoginSurface;
  hasBotUsername: boolean;
}): boolean {
  return (
    input.miniAppResolved &&
    !input.miniApp &&
    input.surface === "code" &&
    input.hasBotUsername
  );
}

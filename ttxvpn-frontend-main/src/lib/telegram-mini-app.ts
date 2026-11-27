export interface TelegramMiniAppWebAppLike {
  initData?: unknown;
  initDataUnsafe?: {
    user?: {
      id?: unknown;
    } | null;
  } | null;
}

export interface TelegramMiniAppIdentity {
  // Keep the raw signed payload intact. The backend validates its signature;
  // the browser must never parse, rewrite, or treat these fields as proof.
  initData: string;
  userId: string | null;
}

export const TELEGRAM_NATIVE_CONNECTION_REDIRECT_PATH = "/subscription/open";

function normalizeTelegramUserId(value: unknown): string | null {
  if (typeof value === "number") {
    return Number.isSafeInteger(value) && value > 0 ? String(value) : null;
  }
  if (typeof value === "string" && /^[1-9]\d*$/.test(value)) {
    return value;
  }
  return null;
}

export function readTelegramMiniAppIdentity(
  webApp: TelegramMiniAppWebAppLike | null | undefined,
): TelegramMiniAppIdentity {
  const initData = typeof webApp?.initData === "string" ? webApp.initData : "";
  const userId = normalizeTelegramUserId(webApp?.initDataUnsafe?.user?.id);
  return { initData, userId };
}

export function hasTelegramMiniAppInitData(webApp: TelegramMiniAppWebAppLike | null | undefined): boolean {
  return readTelegramMiniAppIdentity(webApp).initData.trim().length > 0;
}

const TELEGRAM_LAUNCH_HASH_PATTERN = /(?:^|[#?&])tgWebApp[A-Za-z]+=/;

function hasStoredTelegramLaunchParams(storedInitParams: string | null): boolean {
  if (!storedInitParams) return false;
  try {
    const parsed: unknown = JSON.parse(storedInitParams);
    if (!parsed || typeof parsed !== "object") return false;
    return Object.keys(parsed).some((key) => key.startsWith("tgWebApp"));
  } catch {
    return false;
  }
}

export function hasTelegramMiniAppLaunchParams(locationHash: string, storedInitParams: string | null): boolean {
  return TELEGRAM_LAUNCH_HASH_PATTERN.test(locationHash) || hasStoredTelegramLaunchParams(storedInitParams);
}

export function matchesTelegramSession(
  sessionTelegramId: number | null | undefined,
  telegramUserId: string | null,
): boolean {
  return sessionTelegramId != null && telegramUserId != null && String(sessionTelegramId) === telegramUserId;
}

export function buildTelegramNativeConnectionRedirectUrl(target: string, origin: string, clientName?: string): string {
  const redirectUrl = new URL(TELEGRAM_NATIVE_CONNECTION_REDIRECT_PATH, origin);
  const params = new URLSearchParams({ url: target });
  if (clientName) params.set("client", clientName);
  redirectUrl.hash = params.toString();
  return redirectUrl.href;
}

export function openTelegramMiniAppNativeConnection(target: string, clientName?: string): boolean {
  if (typeof window === "undefined") return false;

  const webApp = window.Telegram?.WebApp;
  if (!webApp || !hasTelegramMiniAppInitData(webApp) || typeof webApp.openLink !== "function") {
    return false;
  }

  try {
    webApp.openLink(buildTelegramNativeConnectionRedirectUrl(target, window.location.origin, clientName));
    return true;
  } catch {
    return false;
  }
}

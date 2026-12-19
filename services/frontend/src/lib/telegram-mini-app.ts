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

// Local comparison hint only. The backend validates the signed payload before
// issuing a session; this value never authorizes access by itself.
function readTelegramInitDataUserId(initData: string): string | null {
  if (!initData) return null;
  try {
    const rawUser = new URLSearchParams(initData).get("user");
    if (!rawUser) return null;
    const parsed: unknown = JSON.parse(rawUser);
    if (!parsed || typeof parsed !== "object") return null;
    return normalizeTelegramUserId((parsed as { id?: unknown }).id);
  } catch {
    return null;
  }
}

export function readTelegramMiniAppIdentity(
  webApp: TelegramMiniAppWebAppLike | null | undefined,
  fallbackInitData = "",
): TelegramMiniAppIdentity {
  const webAppInitData = typeof webApp?.initData === "string" ? webApp.initData : "";
  const initData = webAppInitData.trim() ? webAppInitData : fallbackInitData;
  const userId =
    normalizeTelegramUserId(webApp?.initDataUnsafe?.user?.id) ??
    readTelegramInitDataUserId(initData);
  return { initData, userId };
}

// Telegram puts the signed launch payload into the URL hash as tgWebAppData
// and stores the parsed launch parameters in sessionStorage. Reading that raw
// value mirrors telegram-web-app.js and keeps Mini App login working when
// telegram.org itself is unreachable. The value is never trusted locally.
export function readTelegramMiniAppInitDataFromLaunch(
  locationHash: string,
  storedInitParams: string | null,
): string {
  const hash = locationHash.startsWith("#") ? locationHash.slice(1) : locationHash;
  const queryIndex = hash.indexOf("?");
  const hashQuery = queryIndex >= 0 ? hash.slice(queryIndex + 1) : hash;
  const fromHash = new URLSearchParams(hashQuery).get("tgWebAppData");
  if (fromHash && fromHash.trim()) return fromHash;

  if (!storedInitParams) return "";
  try {
    const parsed: unknown = JSON.parse(storedInitParams);
    if (!parsed || typeof parsed !== "object") return "";
    const value = (parsed as { tgWebAppData?: unknown }).tgWebAppData;
    return typeof value === "string" && value.trim() ? value : "";
  } catch {
    return "";
  }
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

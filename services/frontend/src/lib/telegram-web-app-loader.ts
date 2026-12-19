import {
  hasTelegramMiniAppLaunchParams,
  readTelegramMiniAppInitDataFromLaunch,
} from "@/lib/telegram-mini-app";

// ── Constants ─────────────────────────────────────────────────────────────

export const TELEGRAM_WEB_APP_SCRIPT_URL = "https://telegram.org/js/telegram-web-app.js";
export const TELEGRAM_WEB_APP_LOAD_TIMEOUT_MS = 8_000;

const STORED_INIT_PARAMS_KEY = "__telegram__initParams";

type TelegramWebApp = NonNullable<NonNullable<Window["Telegram"]>["WebApp"]>;

let scriptLoad: Promise<boolean> | null = null;

// ── Launch detection ──────────────────────────────────────────────────────

function readStoredInitParams(): string | null {
  try {
    return window.sessionStorage.getItem(STORED_INIT_PARAMS_KEY);
  } catch {
    return null;
  }
}

export function isTelegramMiniAppLaunch(): boolean {
  if (typeof window === "undefined") return false;
  if (window.Telegram?.WebApp) return true;
  return hasTelegramMiniAppLaunchParams(window.location.hash, readStoredInitParams());
}

export function readTelegramMiniAppLaunchInitData(): string {
  if (typeof window === "undefined") return "";
  return readTelegramMiniAppInitDataFromLaunch(window.location.hash, readStoredInitParams());
}

// ── Script loading ────────────────────────────────────────────────────────

function injectTelegramWebAppScript(): Promise<boolean> {
  scriptLoad ??= new Promise<boolean>((resolve) => {
    const script = document.createElement("script");
    script.src = TELEGRAM_WEB_APP_SCRIPT_URL;
    script.async = true;
    script.onload = () => resolve(true);
    script.onerror = () => {
      script.remove();
      scriptLoad = null;
      resolve(false);
    };
    document.head.appendChild(script);
  });
  return scriptLoad;
}

export async function loadTelegramWebApp(
  timeoutMs = TELEGRAM_WEB_APP_LOAD_TIMEOUT_MS,
): Promise<TelegramWebApp | null> {
  if (typeof window === "undefined") return null;
  const current = window.Telegram?.WebApp;
  if (current) return current;
  if (!isTelegramMiniAppLaunch()) return null;

  let timer: number | undefined;
  const timeout = new Promise<boolean>((resolve) => {
    timer = window.setTimeout(() => resolve(false), timeoutMs);
  });
  const loaded = await Promise.race([injectTelegramWebAppScript(), timeout]);
  window.clearTimeout(timer);
  return loaded ? window.Telegram?.WebApp ?? null : null;
}

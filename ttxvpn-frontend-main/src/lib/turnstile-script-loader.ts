import { TURNSTILE_SCRIPT_URL } from "@/lib/turnstile";

// ── Constants ─────────────────────────────────────────────────────────────

// Matches the widget's script-unavailable deadline: a browser that cannot
// reach challenges.cloudflare.com reports the failure instead of keeping a
// challenge pending forever.
export const TURNSTILE_SCRIPT_LOAD_TIMEOUT_MS = 10_000;

// `window.turnstile` stays declared at its single API owner,
// `src/components/security/turnstile-widget.tsx`; the loader only tracks
// script readiness.
declare global {
  interface Window {
    __twenturTurnstileReady?: boolean;
  }
}

let scriptLoad: Promise<boolean> | null = null;

// ── Script loading ────────────────────────────────────────────────────────

/**
 * Injects the Cloudflare Turnstile script on first challenge. The script is
 * deliberately absent from the root layout: in `on_rate_limit` mode almost
 * every page load renders no widget, and a hanging third-party script would
 * otherwise keep the browser tab in a loading state on every page.
 */
function injectTurnstileScript(): Promise<boolean> {
  scriptLoad ??= new Promise<boolean>((resolve) => {
    const script = document.createElement("script");
    script.src = TURNSTILE_SCRIPT_URL;
    script.async = true;
    script.onload = () => {
      window.__twenturTurnstileReady = true;
      window.dispatchEvent(new Event("twentur-turnstile-ready"));
      resolve(true);
    };
    script.onerror = () => {
      script.remove();
      scriptLoad = null;
      resolve(false);
    };
    document.head.appendChild(script);
  });
  return scriptLoad;
}

/**
 * Loads the Turnstile script on demand. The cached promise stays pending past
 * `timeoutMs` (the script may still arrive for a later challenge); only the
 * caller's wait is bounded.
 */
export async function loadTurnstileScript(
  timeoutMs = TURNSTILE_SCRIPT_LOAD_TIMEOUT_MS,
): Promise<boolean> {
  if (typeof window === "undefined") return false;
  if (window.__twenturTurnstileReady) return true;

  let timer: number | undefined;
  const timeout = new Promise<boolean>((resolve) => {
    timer = window.setTimeout(() => resolve(false), timeoutMs);
  });
  const loaded = await Promise.race([injectTurnstileScript(), timeout]);
  window.clearTimeout(timer);
  return loaded;
}

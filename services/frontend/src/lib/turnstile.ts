export const TURNSTILE_SCRIPT_URL = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
export const TURNSTILE_UI_CONTEXT_HEADER = "x-twentur-ui-context";
export const TURNSTILE_CLIENT_CONTEXT_HEADER = "x-twentur-client-context";
export const TURNSTILE_TELEGRAM_MINI_APP_CONTEXT = "telegram_mini_app";
export const TURNSTILE_CLEARANCE_HEADER = "x-twentur-turnstile-clearance";
export const TURNSTILE_CLEARANCE_COOKIE_NAME = "ttx_turnstile_clearance";

export type TurnstileMode = "disabled" | "on_rate_limit" | "always";
export type TurnstileScope = "user_interface" | "global";
export type TurnstileStatus = "disabled" | "incomplete" | "ready";
export type TurnstileChallengeReason = "rate_limit" | "security";

export interface TurnstilePublicConfig {
  enabled: boolean;
  mode: TurnstileMode;
  scope: TurnstileScope;
  site_key: string | null;
  telegram_mini_app_enabled: boolean;
}

export interface TurnstileChallengeResponse {
  required: boolean;
  challenge?: string | null;
  expires_at?: number | null;
}

export interface TurnstileVerifyResponse {
  verified: boolean;
  cleared: boolean;
  clearance?: string | null;
  clearance_expires_at?: number | null;
}

export interface TurnstileErrorPayload {
  detail?: unknown;
  captcha_required?: boolean;
  captcha_challenge?: string;
}

export function shouldSkipTelegramMiniAppChallenge(
  reason: TurnstileChallengeReason,
  telegramMiniAppEnabled: boolean | undefined,
): boolean {
  return reason === "security" && telegramMiniAppEnabled !== true;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

export function getTurnstileChallenge(value: unknown): string | null {
  if (!isRecord(value)) return null;
  if (value.captcha_required === true && typeof value.captcha_challenge === "string") {
    return value.captcha_challenge;
  }
  return getTurnstileChallenge(value.detail);
}

export function isTurnstileRequiredPayload(value: unknown): boolean {
  if (!isRecord(value)) return false;
  return value.detail === "turnstile_required" || getTurnstileChallenge(value) !== null;
}

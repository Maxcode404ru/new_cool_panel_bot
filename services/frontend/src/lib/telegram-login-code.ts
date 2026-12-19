export const LOGIN_CODE_POLL_INTERVAL_MS = 5_000;
export const LOGIN_CODE_REQUEST_RETRY_MS = 10_000;
export const LOGIN_CODE_EXPIRY_GRACE_MS = 1_500;

export type TelegramLoginCodeStatus = "pending" | "expired" | "confirmed" | "already_used";

export type TelegramLoginCodePhase =
  | "idle"
  | "loading"
  | "ready"
  | "error"
  | "rate_limited"
  | "confirmed";

export interface LoginCodeRequestGate {
  enabled: boolean;
  hasActiveCode: boolean;
  loading: boolean;
  retryAt: number | null;
  now?: number;
}

export interface LoginCodePollGate {
  visible: boolean;
  hasPollToken: boolean;
  phase: TelegramLoginCodePhase;
  expiresAt: number | null;
  retryAt: number | null;
  now?: number;
}

export type TelegramLoginCodeRefreshAction = "wait" | "request";

export function telegramLoginCodeRefreshAction(input: {
  retryAt: number | null;
  now?: number;
}): TelegramLoginCodeRefreshAction {
  if (input.retryAt !== null && input.retryAt > (input.now ?? Date.now())) return "wait";
  return "request";
}

export function isTelegramLoginCodeActive(
  code: string | null,
  expiresAt: number | null,
  now: number = Date.now()
): boolean {
  return Boolean(code) && expiresAt !== null && expiresAt > now;
}

export function shouldRequestTelegramLoginCode(input: LoginCodeRequestGate): boolean {
  if (!input.enabled || input.hasActiveCode || input.loading) return false;
  return input.retryAt === null || input.retryAt <= (input.now ?? Date.now());
}

export type TelegramLoginCodeFocusAction = "poll" | "expire" | "none";

export function telegramLoginCodeFocusAction(input: LoginCodePollGate): TelegramLoginCodeFocusAction {
  if (!input.visible || !input.hasPollToken || input.phase !== "ready") return "none";
  const now = input.now ?? Date.now();
  if (input.retryAt !== null && input.retryAt > now) return "none";
  if (input.expiresAt !== null && input.expiresAt <= now) return "expire";
  return "poll";
}

export function telegramLoginCodePollDelayMs(input: {
  retryAfterSeconds?: number | null;
  expiresAt: number | null;
  now?: number;
  intervalMs?: number;
}): number {
  const now = input.now ?? Date.now();
  const interval = input.intervalMs ?? LOGIN_CODE_POLL_INTERVAL_MS;
  if (input.retryAfterSeconds && input.retryAfterSeconds > 0) {
    return input.retryAfterSeconds * 1000;
  }
  if (input.expiresAt === null) return interval;
  return Math.max(0, Math.min(interval, input.expiresAt - now));
}

export function telegramLoginCodeRefreshDelayMs(input: {
  expiresAt: number | null;
  now?: number;
  graceMs?: number;
}): number | null {
  if (input.expiresAt === null) return null;
  const now = input.now ?? Date.now();
  const grace = input.graceMs ?? LOGIN_CODE_EXPIRY_GRACE_MS;
  return Math.max(0, input.expiresAt + grace - now);
}

export function normalizeTelegramLoginCodeStatus(value: unknown): TelegramLoginCodeStatus | null {
  if (value === "pending" || value === "expired" || value === "confirmed" || value === "already_used") {
    return value;
  }
  return null;
}

export function formatTelegramLoginCodeCountdown(totalSeconds: number): string {
  const clamped = Math.max(0, Math.ceil(totalSeconds));
  const minutes = Math.floor(clamped / 60);
  const seconds = clamped % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

export const DEFAULT_RETRY_AFTER_SECONDS = 30;
const MAX_RETRY_AFTER_SECONDS = 3600;

export function isRateLimitedResponse(response: Pick<Response, "status">): boolean {
  return response.status === 429;
}

function clampRetryAfterSeconds(seconds: number): number {
  return Math.min(MAX_RETRY_AFTER_SECONDS, Math.max(1, seconds));
}

export function parseRetryAfterSeconds(value: string | null | undefined, now: number = Date.now()): number | null {
  const raw = value?.trim();
  if (!raw) return null;
  if (/^\d+$/.test(raw)) return clampRetryAfterSeconds(Number(raw));
  if (!/GMT$/i.test(raw)) return null;
  const retryAt = Date.parse(raw);
  if (Number.isNaN(retryAt)) return null;
  return clampRetryAfterSeconds(Math.ceil((retryAt - now) / 1000));
}

export function retryAfterHeaders(seconds: number | null | undefined): Record<string, string> | undefined {
  return seconds ? { "Retry-After": String(seconds) } : undefined;
}

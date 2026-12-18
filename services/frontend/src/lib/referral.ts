const REF_CODE_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;

export function isValidRefCode(value: string | undefined | null): value is string {
  return typeof value === "string" && REF_CODE_PATTERN.test(value);
}

// Backend-defined final outcomes for POST /me/referral/bind. A final outcome
// must not be retried; a missing/unknown response is transient and keeps the
// referral cookie for a later authorization.
const FINAL_REFERRAL_BIND_REASONS = new Set<string>([
  "ok",
  "empty",
  "already_bound",
  "topup_locked",
  "not_found",
  "self_referral",
]);

export function isFinalReferralBindResult(result: { success: boolean; reason: string }): boolean {
  return result.success || FINAL_REFERRAL_BIND_REASONS.has(result.reason);
}

export const CUSTOM_REF_CODE_MIN_LENGTH = 3;
export const CUSTOM_REF_CODE_MAX_LENGTH = 20;
const CUSTOM_REF_CODE_PATTERN = /^[A-Za-z0-9]{3,20}$/;

export function isValidCustomRefCode(value: string): boolean {
  return CUSTOM_REF_CODE_PATTERN.test(value);
}

const CUSTOM_REF_CODE_INVALID_CHAR = /[^A-Za-z0-9]/;

export function hasInvalidCustomRefCodeChar(value: string): boolean {
  return CUSTOM_REF_CODE_INVALID_CHAR.test(value);
}

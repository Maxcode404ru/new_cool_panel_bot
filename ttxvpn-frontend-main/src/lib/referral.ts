const REF_CODE_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;

export function isValidRefCode(value: string | undefined | null): value is string {
  return typeof value === "string" && REF_CODE_PATTERN.test(value);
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
